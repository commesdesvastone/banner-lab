"""Побудова FFmpeg-команди експорту через монтажну логіку (оптимізовано для максимальної швидкості).

Pause Banner: основне відео розрізається на сегменти в момент паузи; після сегмента кадр
«заморожується» (tpad clone) на тривалість банера, основний звук доповнюється тишею (apad),
звук банера міксується у вікно паузи. Вихідне відео довшає на суму пауз.
Overlay Banner: банер накладається на часовому вікні (в ВИХІДНОМУ часі, зі зсувом на попередні паузи).
Фейди, анімація й затемнення рахуються в `core/timing.py` — тією ж функцією, що й у прев'ю.
Плашка ніколи не зациклюється: поява не довша за сам кліп (з обрізкою і швидкістю).
"""
from __future__ import annotations
import functools
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, replace
from .models import Project, Placement, BannerProfile, PAUSE
from .chroma import banner_key_chain, banner_height, banner_width, scaled_crop
from .probe import MediaInfo, probe, find_tool, run_cmd, _NOWIN
from .applog import get_logger
from .timing import banner_envelope, clip_play_length

_log = get_logger(__name__)

SR = 48000

# Чистий файл для TikTok / Facebook / Instagram: жодних тегів із вхідного відео (назва, коментар, посилання,
# GPS, пристрій, дата, програма монтажу, глави) і без підписів FFmpeg / кодера. SEI (NAL 6) — службовий блок
# відеопотоку, куди libx264 пише свою версію та налаштування. На пікселі й звук це не впливає.
CLEAN_META = ["-map_metadata", "-1", "-map_chapters", "-1",
              "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
              "-bsf:v", "filter_units=remove_types=6"]


@dataclass
class ExportPlan:
    args: list
    total_duration: float
    script_path: str
    encoder_label: str = "CPU · libx264"
    fc_lines: list | None = None # рядки filter_complex, відео + звук (для тестів і діагностики)
    audio_script: str = ""       # окремий граф звуку ("" — звук копіюється або його немає)


def _f(x: float) -> str: return f"{x:.6f}"


def _banner_len(prof: BannerProfile) -> float | None:
    """Скільки секунд плашка грає без зациклення (None — невідомо / зображення)."""
    try:
        raw = probe(prof.path).duration
    except Exception:
        return None
    return clip_play_length(raw, prof.trim_start, prof.trim_end, prof.speed)


@functools.lru_cache(maxsize=1)
def _supports_new_fc_flag() -> bool:
    """Перевіряє підтримку -/filter_complex у поточному білді FFmpeg (результат — у дисковому кеші: перевірка — це
    до трьох запусків ffmpeg, тобто секунди перед першим експортом)."""
    from .mediacache import cached
    try:
        return bool(cached("fcflag", find_tool("ffmpeg"), _detect_new_fc_flag))
    except Exception:
        return False


def warm_up() -> None:
    """Для фонового потоку на старті. Перший запуск ffprobe/ffmpeg після ввімкнення комп'ютера буває 3–12 с (диск,
    перевірка антивірусом) — хай це мине до того, як користувач відкриє відео. Далі — усе, що перший експорт інакше
    рахував би сам: кодер і прапорець FFmpeg."""
    for tool in ("ffprobe", "ffmpeg"):
        run_cmd([find_tool(tool), "-version"])
    detect_best_encoder()
    _supports_new_fc_flag()


def _detect_new_fc_flag() -> bool:
    try:
        out = run_cmd([find_tool("ffmpeg"), "-hide_banner", "-h"]).stdout or ""
        if "-/filter_complex" in out:
            return True
        r = run_cmd([find_tool("ffmpeg"), "-version"])
        m = re.search(r"ffmpeg version\s+(?:n)?(\d+)\.", r.stdout or "")
        if m:
            return int(m.group(1)) >= 7
        # нічні збірки («ffmpeg version N-127650-g…») не мають номера версії — перевіряємо прапорець напряму
        fd, sc = tempfile.mkstemp(suffix=".txt", prefix="bs_fc_probe_"); os.close(fd)
        try:
            with open(sc, "w", encoding="utf-8") as fh:
                fh.write("[0:v]null[v]")
            t = run_cmd([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=s=16x16:d=0.04",
                         "-/filter_complex", sc, "-map", "[v]", "-f", "null", "-"])
            return t.returncode == 0
        finally:
            try: os.remove(sc)
            except OSError: pass
    except Exception:
        return False


CPU_TURBO: tuple[str, str, list[str]] = (
    "libx264", "CPU · libx264 (Turbo HQ)",
    ["-c:v", "libx264", "-preset", "superfast", "-crf", "18", "-profile:v", "high", "-threads", "0"])

# Налаштування «Апаратне прискорення» (core/settings.py → hw_accel). Вимкнено — лише програмне декодування
# і кодер libx264 (на випадок збійних драйверів GPU). Вмикається/вимикається з GUI через set_hw_accel().
_HW_ACCEL = True


def set_hw_accel(on: bool) -> None:
    global _HW_ACCEL
    _HW_ACCEL = bool(on)


def hw_accel_enabled() -> bool:
    return _HW_ACCEL


def active_encoder() -> tuple[str, str, list[str]]:
    """Кодер для режиму "auto" з урахуванням налаштування апаратного прискорення."""
    return detect_best_encoder() if _HW_ACCEL else CPU_TURBO


@functools.lru_cache(maxsize=1)
def detect_best_encoder() -> tuple[str, str, list[str]]:
    """Результат бенчмарку кешується на диску на 7 днів (поки не змінився ffmpeg), щоб старт не вантажив GPU/CPU."""
    import json
    from .store import app_dir
    cache = app_dir() / "encoder.json"
    try:
        ff = find_tool("ffmpeg"); st = os.stat(ff)
        sig = f"v2|{os.path.abspath(ff)}|{st.st_size}|{int(st.st_mtime)}"
    except Exception:
        sig = ""
    try:
        d = json.loads(cache.read_text(encoding="utf-8"))
        if d.get("sig") == sig and time.time() - d.get("ts", 0) < 7 * 86400:
            return d["name"], d["label"], list(d["args"])
    except Exception:
        pass
    res = _benchmark_encoders()
    try:
        cache.write_text(json.dumps({"sig": sig, "ts": time.time(), "name": res[0], "label": res[1], "args": res[2]},
                                    ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return res


def _benchmark_encoders() -> tuple[str, str, list[str]]:
    """Автоматично підбирає найшвидший робочий відеокодек із високою якістю для ПК.
    Повертає (encoder_name, human_label, ffmpeg_video_args).
    """
    ff = find_tool("ffmpeg")
    candidates = [
        ("h264_nvenc", "GPU · NVIDIA NVENC (Turbo)",
         ["-c:v", "h264_nvenc", "-preset", "p3", "-rc", "vbr", "-cq", "18", "-b:v", "0", "-profile:v", "high"]),
        ("h264_nvenc", "GPU · NVIDIA NVENC",
         ["-c:v", "h264_nvenc", "-preset", "p3", "-cq", "18", "-b:v", "0"]),
        ("h264_qsv", "GPU · Intel QuickSync (Turbo)",
         ["-c:v", "h264_qsv", "-preset", "veryfast", "-look_ahead", "0", "-global_quality", "18"]),
        ("h264_qsv", "GPU · Intel QuickSync",
         ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "18"]),
        ("h264_amf", "GPU · AMD AMF (Turbo)",
         ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "18", "-qp_p", "18"]),
    ]
    try:
        enc_list = run_cmd([ff, "-hide_banner", "-encoders"]).stdout or ""
    except Exception:
        enc_list = ""

    working = []
    seen = set()
    for name, label, vargs in candidates:
        if name not in enc_list or name in seen:
            continue
        try:
            r = run_cmd([
                ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:r=30:d=0.04",
                "-frames:v", "1", "-pix_fmt", "yuv420p", *vargs, "-f", "null", "-"
            ])
            if r.returncode == 0:
                seen.add(name)
                working.append((name, label, vargs))
        except Exception:
            continue

    if not working:
        return CPU_TURBO

    # Робочий GPU-кодер має пріоритет: він звільняє процесор для фільтрів (ключ, накладання, затемнення),
    # а короткий бенчмарк несправедливо карає GPU за час ініціалізації. Порядок: NVENC > QuickSync > AMF.
    return working[0]


def _encoder_args(encoder: str, crf: int, preset: str) -> tuple[str, list[str]]:
    if encoder == "auto":
        _, label, vargs = active_encoder()
        return label, vargs
    if encoder == "cpu_turbo":                # запасний варіант export_one, коли GPU-кодер відмовив
        return CPU_TURBO[1], CPU_TURBO[2]
    if encoder == "h264_nvenc":
        return "GPU · NVIDIA NVENC", ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(crf), "-b:v", "0"]
    if encoder == "h264_qsv":
        return "GPU · Intel QuickSync", ["-c:v", "h264_qsv", "-global_quality", str(crf)]
    if encoder == "h264_amf":
        return "GPU · AMD AMF", ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
    return "CPU · libx264", ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-threads", "0"]


def _write_script(lines: list[str]) -> str:
    fd, path = tempfile.mkstemp(suffix=".txt", prefix="bs_filter_")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(";\n".join(lines))
    return path


def _hwaccel_for(venc: list[str], codec: str) -> str:
    """Декодер для апаратного експорту. "auto" у Windows бере DXVA2, і декодер NVIDIA (NVDEC) простоює, тож із NVENC
    просимо його прямо: пачка на 12–16 % швидша, кадри ті самі, що з DXVA2. Лише H.264 і HEVC: AV1 старші карти
    не декодують, і експорт починався б двічі."""
    return "cuda" if "h264_nvenc" in venc and codec in ("h264", "hevc") else "auto"


def build_plan(project: Project, profiles: dict, src: MediaInfo, out_path: str,
               encoder: str = "auto", crf: int = 18, preset: str = "veryfast",
               hwdec: bool = False, video_only: bool = False, out_short: int = 0,
               loudness: bool = False, duck: bool = True, final_path: str = "") -> ExportPlan:
    """final_path — остаточна назва, якщо out_path тимчасовий: саме її не можна ставити поверх вхідних файлів."""
    fps = src.fps if (src.fps and not math.isnan(src.fps) and 1.0 <= src.fps <= 120.0) else 30.0
    frame = 1.0 / fps
    W, H = src.width, src.height

    out_abs = os.path.abspath(final_path or out_path)
    if os.path.abspath(project.video_path) == out_abs:
        raise ValueError("Вихідний файл не може перезаписувати вхідне відео.")

    # --- 1. валідні появи, відсортовані ---
    pls = []
    for p in project.placements:
        prof = profiles.get(p.profile_id)
        if not prof or not os.path.exists(prof.path) or p.duration <= 0:
            continue
        if os.path.abspath(prof.path) == out_abs:
            raise ValueError("Вихідний файл не може перезаписувати файл банера.")
        if p.start >= src.duration - frame:
            continue
        max_len = _banner_len(prof)
        # старі проєкти: поява довша за кліп — обрізаємо копію до довжини кліпу (без зациклення)
        pls.append(replace(p, duration=max_len) if max_len is not None and p.duration > max_len else p)
    pls.sort(key=lambda p: p.start)
    pauses = [p for p in pls if p.mode == PAUSE]
    overlays = [p for p in pls if p.mode != PAUSE]

    # --- 2. сегменти основного відео ---
    cut_t, prev = [], 0.0
    for p in pauses:
        t = min(max(p.start, prev + frame), src.duration - frame)
        t = round(round(t * fps) / fps, 6)           # вирівнювання по кадрах
        if t <= prev:
            t = prev + frame
        cut_t.append(t); prev = t
    n_seg = len(pauses) + 1
    bounds = [0.0] + cut_t + [src.duration]
    pause_out_start, acc = [], 0.0
    for t, p in zip(cut_t, pauses, strict=True):
        pause_out_start.append(t + acc); acc += p.duration
    total = src.duration + acc

    def out_time_of_source(s):        # час джерела -> вихідний час
        shift = sum(p.duration for t, p in zip(cut_t, pauses, strict=True) if t <= s)
        return s + shift

    # Відео і звук — два незалежні графи (fc / afc): FFmpeg 7+ виконує кожен у своєму потоці, тож loudnorm і
    # мікшування не гальмують відео. Результат побітово той самий, що з одним графом.
    fc: list[str] = []
    afc: list[str] = []
    inputs: list[str] = []
    # --- 3. основне відео ---
    if n_seg == 1:
        fc.append("[0:v]setsar=1[vm]")
    else:
        fc.append(f"[0:v]fps={_f(fps)},setsar=1,split={n_seg}" + "".join(f"[s{i}]" for i in range(n_seg)))
        for i in range(n_seg):
            a, b = bounds[i], bounds[i + 1]
            pad = f",tpad=stop_mode=clone:stop_duration={_f(pauses[i].duration)}" if i < len(pauses) else ""
            zoom_f = ""
            if i < len(pauses):
                pr = pauses[i].resolved(profiles[pauses[i].profile_id])
                if pr.get("bg_zoom") and float(pr.get("bg_zoom_pct", 0) or 0) > 0.05 and pauses[i].duration > 0.05:
                    z = float(pr["bg_zoom_pct"]) / 100.0
                    seg_len = max(0.0, b - a)
                    pdur = pauses[i].duration
                    z_expr = f"1+if(between(t,{_f(seg_len)},{_f(seg_len + pdur)}),{_f(z)}*sin(PI*(t-{_f(seg_len)})/{_f(pdur)}),0)"
                    zoom_f = (f",scale=w='max({W},trunc(iw*({z_expr})/2)*2)'"
                              f":h='max({H},trunc(ih*({z_expr})/2)*2)':eval=frame:flags=bilinear"
                              f",crop={W}:{H}:(iw-{W})/2:(ih-{H})/2")
            fc.append(f"[s{i}]trim=start={_f(a)}:end={_f(b)},setpts=PTS-STARTPTS{pad}{zoom_f}[v{i}]")
        fc.append("".join(f"[v{i}]" for i in range(n_seg)) + f"concat=n={n_seg}:v=1:a=0[vm]")

    # --- 4. основне аудіо ---
    if video_only:
        pass
    elif src.has_audio:
        if n_seg == 1:
            afc.append(f"[0:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo[am]")
        else:
            afc.append(f"[0:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={n_seg}"
                      + "".join(f"[as{i}]" for i in range(n_seg)))
            for i in range(n_seg):
                a, b = bounds[i], bounds[i + 1]
                pad = f",apad=pad_dur={_f(pauses[i].duration)}" if i < len(pauses) else ""
                afc.append(f"[as{i}]atrim=start={_f(a)}:end={_f(b)},asetpts=PTS-STARTPTS{pad}[a{i}]")
            afc.append("".join(f"[a{i}]" for i in range(n_seg)) + f"concat=n={n_seg}:v=0:a=1[am]")
    else:
        afc.append(f"anullsrc=r={SR}:cl=stereo,atrim=0:{_f(total)},asetpts=PTS-STARTPTS[am]")

    # --- 5. банери (дедуплікація декодування та хромакею + масштабування ДО хромакею) ---
    jobs = []  # (placement, profile, out_start)
    for p, os_ in zip(pauses, pause_out_start, strict=True):
        jobs.append((p, profiles[p.profile_id], os_))
    for p in overlays:
        jobs.append((p, profiles[p.profile_id], out_time_of_source(p.start)))

    has_audio_cache: dict[str, bool] = {}
    def banner_has_audio(path: str) -> bool:
        if path not in has_audio_cache:
            try:
                has_audio_cache[path] = probe(path).has_audio
            except Exception:
                has_audio_cache[path] = False
        return has_audio_cache[path]

    groups: dict[tuple, list[tuple[int, Placement, BannerProfile, float]]] = defaultdict(list)
    for k, (p, prof, S) in enumerate(jobs):
        r = p.resolved(prof)
        bw = banner_width(W, r["scale"])
        gkey = (prof.path, bw, prof.key_enabled, prof.key_color, prof.intensity, prof.shadows, round(r["rotation"], 2), round(r["trim_start"], 2), round(r["trim_end"], 2), round(r["speed"], 2))
        groups[gkey].append((k, p, prof, S))

    job_v_info: dict[int, tuple[str, Placement, BannerProfile, float]] = {}
    audio_labels = ["am"]
    group_geom: dict[int, tuple | None] = {}
    job_geom: dict[int, tuple | None] = {}

    for g_idx, (gkey, items) in enumerate(groups.items()):
        path, bw, key_en, key_col, key_int, key_sh, rot, ts, te, spd = gkey
        max_d = max(p.duration for _, p, _, _ in items)
        idx = g_idx + 1
        try: b_info = probe(path)
        except Exception: b_info = None
        spd_c = max(0.25, min(4.0, spd))
        need_src = max_d * spd_c + 0.1           # скільки секунд джерела потрібно з урахуванням швидкості
        clip_d = None
        if b_info and b_info.duration > ts + te + 0.1:
            clip_d = max(0.1, b_info.duration - ts - te)
        # плашка ніколи не зациклюється: читаємо лише потрібний шматок файлу (без -stream_loop)
        in_args = ["-ss", _f(ts)] if ts > 0.01 else []
        in_args += ["-t", _f(min(need_src, clip_d) if clip_d is not None else need_src)]
        inputs += [*in_args, "-i", path]

        # Обрізаємо прозорі поля (лише без повороту): менше пікселів змішувати — той самий результат
        crop = None
        if b_info and b_info.width and abs(rot) <= 0.01:
            from .bbox import content_bbox
            crop = content_bbox(path, b_info.width, b_info.height, key_en, key_col, key_int, key_sh, ts, te,
                                span=min(need_src, clip_d) if clip_d else need_src)
        # Спершу масштабуємо ВСЮ плашку (як і раніше), потім вирізаємо видиму частину в цілих пікселях:
        # кожен піксель результату ідентичний до необрізаного варіанту, лише без зайвих прозорих полів.
        bh = banner_height(bw, b_info.width, b_info.height) if (b_info and b_info.width) else None
        geom = None
        rect = scaled_crop(crop, b_info.width, bw, bh) if (crop and bh and b_info) else None
        if rect:
            geom = (rect[0], rect[1], bw, bh)
        chain = banner_key_chain(_f(fps), bw, bh, rect, key_en, key_col, key_int, key_sh)
        group_geom[g_idx] = geom

        if abs(rot) > 0.01:
            ang = f"{rot}*PI/180"
            chain.append(f"rotate=a={ang}:c=none:ow=rotw({ang}):oh=roth({ang})")
        if abs(spd - 1.0) > 0.01:
            chain.append(f"setpts=(PTS-STARTPTS)/{_f(spd_c)}")
        else:
            chain.append("setpts=PTS-STARTPTS")

        if len(items) == 1:
            k, p, prof, S = items[0]
            v_lbl = f"bg{g_idx}"
            job_geom[k] = geom
            fc.append(f"[{idx}:v]" + ",".join(chain) + f"[{v_lbl}]")
            job_v_info[k] = (v_lbl, p, prof, S)
        else:
            split_lbls = "".join(f"[bg{g_idx}_{j}]" for j in range(len(items)))
            fc.append(f"[{idx}:v]" + ",".join(chain) + f",split={len(items)}{split_lbls}")
            for j, (k, p, prof, S) in enumerate(items):
                job_v_info[k] = (f"bg{g_idx}_{j}", p, prof, S)
        for k, *_ in items:
            job_geom[k] = geom

        # Аудіо банера (якщо хоча б одна поява у групі грає звук і файл має аудіо)
        aud_items = [] if video_only else [(k, p, S) for k, p, _, S in items if p.plays_audio and banner_has_audio(path)]
        if aud_items:
            if len(aud_items) == 1:
                k, p, S = aud_items[0]
                ms = int(round(S * 1000))
                spd_f = f"atempo={_f(max(0.5, min(2.0, spd)))}," if abs(spd - 1.0) > 0.01 else ""
                afc.append(f"[{idx}:a]{spd_f}aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                          f"atrim=0:{_f(p.duration)},asetpts=PTS-STARTPTS,adelay={ms}|{ms}[ba{k}]")
                audio_labels.append(f"ba{k}")
            else:
                asplit_lbls = "".join(f"[bag{g_idx}_{j}]" for j in range(len(aud_items)))
                spd_f = f"atempo={_f(max(0.5, min(2.0, spd)))}," if abs(spd - 1.0) > 0.01 else ""
                afc.append(f"[{idx}:a]{spd_f}aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={len(aud_items)}{asplit_lbls}")
                for j, (k, p, S) in enumerate(aud_items):
                    ms = int(round(S * 1000))
                    afc.append(f"[bag{g_idx}_{j}]atrim=0:{_f(p.duration)},asetpts=PTS-STARTPTS,adelay={ms}|{ms}[ba{k}]")
                    audio_labels.append(f"ba{k}")

    # Затемнення фону: ОДИН фільтр eq на все відео замість повнокадрового overlay на кожну плашку.
    # eq(contrast=1-a, brightness=-0.43a, saturation=1-a) == накладання чорного з прозорістю a (±1 рівень з 255),
    # але без змішування альфа-шару 1080x1920 — це в рази дешевше.
    dim_terms, dim_wins = [], []
    for k in range(len(jobs)):
        _, p, prof, S = job_v_info[k]
        r = p.resolved(prof); D = p.duration
        dim_pct = int(r.get("bg_dim", 0) or 0)
        if dim_pct <= 0:
            continue
        dim_a = max(0.0, min(0.85, dim_pct / 100.0))
        df = banner_envelope(D, r).dim_fade
        if df > 0.01:
            dim_terms.append(f"{dim_a:.4f}*clip(min((t-{_f(S)})/{_f(df)},({_f(S + D)}-t)/{_f(df)}),0,1)")
        else:
            dim_terms.append(f"{dim_a:.4f}*between(t,{_f(S)},{_f(S + D)})")
        dim_wins.append(f"between(t,{_f(S)},{_f(S + D)})")
    cur = "vm"
    if dim_terms:
        a_expr = dim_terms[0]
        for t_ in dim_terms[1:]:
            a_expr = f"max({a_expr},{t_})"
        fc.append(f"[vm]eq=contrast='1-({a_expr})':brightness='-0.43*({a_expr})':saturation='1-({a_expr})'"
                  f":eval=frame:enable='{'+'.join(dim_wins)}'[vdim]")
        cur = "vdim"

    for k in range(len(jobs)):
        src_lbl, p, prof, S = job_v_info[k]
        D = p.duration
        r = p.resolved(prof)

        # Фейди й анімація — спільна з прев'ю функція (core/timing.py)
        env = banner_envelope(D, r)
        anim, ad, fi, fo = env.anim, env.anim_dur, env.fade_in, env.fade_out
        b_chain = [f"trim=0:{_f(D)}", "setpts=PTS-STARTPTS"]
        if fi > 0: b_chain.append(f"fade=t=in:st=0:d={_f(fi)}:alpha=1")
        if fo > 0: b_chain.append(f"fade=t=out:st={_f(D - fo)}:d={_f(fo)}:alpha=1")
        b_chain.append(f"setpts=PTS+{_f(S)}/TB")
        fc.append(f"[{src_lbl}]" + ",".join(b_chain) + f"[b{k}]")

        g = job_geom.get(k)
        if g:   # обрізана плашка: позиція рахується від повного (необрізаного) розміру
            ox, oy, fw, fh = g
            x_base = f"{r['cx']:.5f}*W-{fw}/2+{ox}"
            y_base = f"{r['cy']:.5f}*H-{fh}/2+{oy}"
        else:
            x_base = f"{r['cx']:.5f}*W-w/2"
            y_base = f"{r['cy']:.5f}*H-h/2"
        y_expr = y_base
        if anim == "slide_up" and ad > 0.01:
            y_expr = f"if(lt(t-{_f(S)},{_f(ad)}),{y_base}+0.08*H*pow(1-(t-{_f(S)})/{_f(ad)},2),{y_base})"
        elif anim == "slide_down" and ad > 0.01:
            y_expr = f"if(lt(t-{_f(S)},{_f(ad)}),{y_base}-0.08*H*pow(1-(t-{_f(S)})/{_f(ad)},2),{y_base})"
        elif anim == "pop" and ad > 0.01:
            y_expr = f"if(lt(t-{_f(S)},{_f(ad)}),{y_base}-0.03*H*sin((t-{_f(S)})/{_f(ad)}*PI),{y_base})"
        # без анімації позиція стала — рахуємо вираз один раз, а не на кожному кадрі
        ev = ":eval=init" if y_expr == y_base else ""

        nxt = f"o{k}"
        fc.append(f"[{cur}][b{k}]overlay=x='{x_base}':y='{y_expr}'{ev}"
                  f":eof_action=pass:enable='between(t,{_f(S)},{_f(S + D)})'[{nxt}]")
        cur = nxt

    # Приглушення основного звуку, поки звучить Overlay-плашка (у Pause основний звук і так на паузі)
    duck_w = []
    if duck and not video_only and src.has_audio:
        for p, prof, S in jobs:
            if p.mode != PAUSE and p.plays_audio and banner_has_audio(prof.path):
                duck_w.append((S, p.duration))
    if duck_w:
        rf = 0.15                                  # плавний вхід/вихід приглушення, с
        terms = [f"clip(min((t-{_f(S)})/{rf},({_f(S + D)}-t)/{rf}),0,1)" for S, D in duck_w]
        dk = terms[0]
        for t_ in terms[1:]:
            dk = f"max({dk},{t_})"
        afc.append(f"[am]volume='1-0.75*({dk})':eval=frame[amd]")   # −12 дБ під плашкою
        audio_labels[0] = "amd"
    # Пряме копіювання звуку 1:1 — лише для кодеків, які MP4-плеєри й соцмережі точно розуміють: PCM із .mov чи
    # Opus/Vorbis із .webm/.mkv перекодовуємо в AAC.
    copy_audio = (not video_only) and (not loudness) and (src.has_audio and n_seg == 1 and len(audio_labels) == 1) \
        and src.audio_codec in ("", "aac", "mp3")
    if copy_audio:
        afc = []
    if video_only:
        a_label = ""
    elif len(audio_labels) > 1:
        afc.append("".join(f"[{l}]" for l in audio_labels)
                  + f"amix=inputs={len(audio_labels)}:normalize=0:duration=first:dropout_transition=0,"
                    f"alimiter=limit=0.98[aout]")
        a_label = "aout"
    else:
        a_label = audio_labels[0]
    if loudness and not video_only:
        # гучність як рекомендують платформи коротких відео: −14 LUFS, піки не вище −1,5 dBTP
        afc.append(f"[{a_label}]loudnorm=I=-14:TP=-1.5:LRA=11,aresample={SR}[aln]")
        a_label = "aln"
    if out_short and min(W, H) > out_short:
        # пресет «Чернетка»: менша сторона = out_short (масштаб наприкінці — геометрія плашок не змінюється)
        sc = f"scale=-2:{out_short}" if H < W else f"scale={out_short}:-2"
        fc.append(f"[{cur}]{sc}:flags=bicubic,format=yuv420p[vout]")
    else:
        fc.append(f"[{cur}]format=yuv420p[vout]")

    # --- 6. кодек ---
    enc_label, venc = _encoder_args(encoder, crf, preset)

    flag = "-/filter_complex" if _supports_new_fc_flag() else "-filter_complex_script"
    script = _write_script(fc)
    a_script = _write_script(afc) if afc else ""
    fcflag = [flag, script, *([flag, a_script] if a_script else [])]
    if video_only:
        a_map = ["-an"]
    elif copy_audio:
        a_map = ["-map", "0:a:0", "-c:a", "copy"]
    else:
        a_map = ["-map", f"[{a_label}]", "-c:a", "aac", "-b:a", "192k", "-ar", str(SR)]
    args = [find_tool("ffmpeg"), "-y", "-nostdin", "-hide_banner", "-nostats", "-progress", "pipe:1",
            *(["-hwaccel", _hwaccel_for(venc, src.video_codec)] if hwdec else []), "-i", project.video_path, *inputs, *fcflag,
            "-map", "[vout]", *a_map, *CLEAN_META, *venc,
            "-r", _f(fps), "-pix_fmt", "yuv420p",
            "-t", _f(total), *([] if video_only else ["-movflags", "+faststart"]), out_path]
    return ExportPlan(args, total, script, enc_label, fc_lines=fc + afc, audio_script=a_script)


def run_export(plan: ExportPlan, on_progress=None, cancel_event: threading.Event | None = None) -> None:
    """Блокуюча функція: запускати в окремому потоці. on_progress(0..1)."""
    t0 = time.perf_counter()
    try:
        _run_export(plan, on_progress, cancel_event)
    finally:
        note_timing(time.perf_counter() - t0, "RENDER " + " ".join(map(str, plan.args))[:220])
        for s in (plan.script_path, plan.audio_script):
            if s:
                try: os.remove(s)
                except OSError: pass


def _run_export(plan: ExportPlan, on_progress=None, cancel_event: threading.Event | None = None) -> None:
    proc = subprocess.Popen(plan.args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            encoding="utf-8", errors="replace", bufsize=1, **_NOWIN)
    err_lines: list[str] = []
    t = threading.Thread(target=lambda: err_lines.extend(proc.stderr or ()), daemon=True)
    t.start()
    try:
        for line in proc.stdout or ():
            if cancel_event is not None and cancel_event.is_set():
                proc.kill(); raise RuntimeError("Експорт скасовано")
            m = re.match(r"out_time_us=(\d+)", line)
            if m and on_progress and plan.total_duration > 0:
                on_progress(min(1.0, int(m.group(1)) / 1e6 / plan.total_duration))
        proc.wait(); t.join(timeout=2)
        if proc.returncode:
            raise RuntimeError("FFmpeg помилка:\n" + ("".join(err_lines[-20:]) or f"код виходу {proc.returncode}"))
        if on_progress: on_progress(1.0)
    finally:
        if proc.poll() is None: proc.kill()
        proc.wait()                               # файл результату звільнено — його можна видалити чи перейменувати


# Заміри кроків експорту — свої в кожному потоці: у пачці два відео експортуються одночасно
_timing = threading.local()


def note_timing(seconds: float, what: str) -> None:
    items = getattr(_timing, "items", None)
    if items is not None:
        items.append((seconds, what))


def _write_timing_log(label: str, total: float):
    """Журнал останнього експорту: last_export.log у папці журналів (поруч із програмою, у Program Files, прав немає)."""
    try:
        from .applog import log_dir
        with open(log_dir() / "last_export.log", "w", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {label}  total {total:.1f}s\n")
            for dt, cmd in sorted(getattr(_timing, "items", None) or [], reverse=True)[:25]:
                fh.write(f"{dt:7.2f}s  {cmd}\n")
    except Exception:
        pass


def _export_one_impl(project: Project, profiles: dict, src: MediaInfo, out_path: str,
               on_progress=None, cancel_event: threading.Event | None = None,
               encoder: str = "auto", draft: bool = False, loudness: bool = False) -> str:
    """Єдина точка експорту одного відео: апаратне декодування (_hwaccel_for); при помилці — повтор без нього,
    а якщо не впорався GPU-кодер (драйвер, зайняті сесії NVENC) — ще раз на процесорі.
    Якщо апаратне прискорення вимкнено в налаштуваннях — одразу програмне декодування.
    Пишемо в тимчасовий файл поруч і перейменовуємо наприкінці: скасування чи помилка не лишає обірваного відео
    й не псує файл, який уже був під цією назвою.
    Повертає підпис використаного кодера.
    """
    _check_writable(out_path)
    part = f"{os.path.splitext(out_path)[0]}.{uuid.uuid4().hex[:6]}.part.mp4"
    def cancelled():
        return cancel_event is not None and cancel_event.is_set()

    last_err: Exception | None = None
    attempts = [(encoder, True), (encoder, False)] if _HW_ACCEL else [(encoder, False)]
    if encoder == "auto" and active_encoder()[0] != CPU_TURBO[0]:
        attempts.append(("cpu_turbo", False))
    for enc, hw in attempts:
        try:
            plan = build_plan(project, profiles, src, part, encoder=enc, hwdec=hw, final_path=out_path,
                              out_short=720 if draft else 0, loudness=loudness)
            run_export(plan, on_progress, cancel_event)
        except Exception as e:
            last_err = e
            _remove_quietly(part)
            if cancelled():
                raise
            _log.warning("Експорт (кодер=%s, hwdec=%s) не вдався: %s", enc, hw, str(e)[-400:])
        else:
            _publish(part, out_path)
            return plan.encoder_label + (" · HW decode" if hw else "") + (" · Чернетка 720p" if draft else "")
    raise last_err or RuntimeError("Експорт не вдався")


def _remove_quietly(path: str) -> None:
    """Прибрати недороблений файл. Windows ще мить тримає його після зупинки FFmpeg — кілька спроб."""
    for _ in range(20):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.1)
    _log.warning("Не вдалося прибрати %s", os.path.basename(path))


def _check_writable(out_path: str) -> None:
    """Файл із такою назвою відкрито в плеєрі — сказати одразу, а не після рендеру."""
    if os.path.exists(out_path):
        try:
            with open(out_path, "r+b"):
                pass
        except OSError as e:
            raise RuntimeError(f"Не можна перезаписати «{os.path.basename(out_path)}»: файл відкритий в іншій програмі "
                               "або захищений від запису") from e


def _publish(part: str, out_path: str) -> None:
    """Готовий файл → остаточна назва. Антивірус чи плеєр може на мить тримати файл — кілька спроб."""
    for i in range(10):
        try:
            os.replace(part, out_path)
            return
        except PermissionError:
            if i == 9:
                raise RuntimeError(f"Відео готове, але «{os.path.basename(out_path)}» зайнятий іншою програмою. "
                                   f"Результат збережено як «{os.path.basename(part)}»") from None
            time.sleep(0.3)


def export_one(project: Project, profiles: dict, src: MediaInfo, out_path: str,
               on_progress=None, cancel_event: threading.Event | None = None,
               encoder: str = "auto", draft: bool = False, loudness: bool = False) -> str:
    _timing.items = []
    t0 = time.perf_counter()
    label = "?"
    try:
        label = _export_one_impl(project, profiles, src, out_path, on_progress, cancel_event, encoder, draft, loudness)
        return label
    finally:
        _write_timing_log(label, time.perf_counter() - t0)
        _log.info("Експорт %s: %s за %.1f с", os.path.basename(out_path), label, time.perf_counter() - t0)
        _timing.items = None
