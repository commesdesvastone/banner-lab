"""Побудова FFmpeg-команди експорту через монтажну логіку (оптимізовано для максимальної швидкості).

Pause Banner: основне відео розрізається на сегменти в момент паузи; після сегмента кадр
«заморожується» (tpad clone) на тривалість банера, основний звук доповнюється тишею (apad),
звук банера міксується у вікно паузи. Вихідне відео довшає на суму пауз.
Overlay Banner: банер накладається на часовому вікні (в ВИХІДНОМУ часі, зі зсувом на попередні паузи).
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
from collections import defaultdict
from dataclasses import dataclass
from .models import Project, Placement, BannerProfile, PAUSE
from .chroma import ffmpeg_key_chain
from .probe import MediaInfo, probe, find_tool, run_cmd, _NOWIN
from .applog import get_logger

_log = get_logger(__name__)

SR = 48000


@dataclass
class ExportPlan:
    args: list
    total_duration: float
    script_path: str
    encoder_label: str = "CPU · libx264"
    inputs: list | None = None   # вхідні аргументи плашок (для окремого аудіопроходу)
    fc_lines: list | None = None # рядки filter_complex
    audio_label: str = ""        # мітка вихідного аудіо або "" (копія оригінального звуку)


def _f(x: float) -> str: return f"{x:.6f}"


@functools.lru_cache(maxsize=1)
def _supports_new_fc_flag() -> bool:
    """Перевіряє підтримку -/filter_complex у поточному білді FFmpeg."""
    try:
        out = run_cmd([find_tool("ffmpeg"), "-hide_banner", "-h"]).stdout or ""
        if "-/filter_complex" in out:
            return True
        r = run_cmd([find_tool("ffmpeg"), "-version"])
        m = re.search(r"ffmpeg version\s+(?:n)?(\d+)\.", r.stdout or "")
        return bool(m and int(m.group(1)) >= 7)
    except Exception:
        return False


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

    cpu_opt = ("libx264", "CPU · libx264 (Turbo HQ)",
               ["-c:v", "libx264", "-preset", "superfast", "-crf", "18", "-profile:v", "high", "-threads", "0"])
    if not working:
        return cpu_opt

    # Робочий GPU-кодер має пріоритет: він звільняє процесор для фільтрів (ключ, накладання, затемнення),
    # а короткий бенчмарк несправедливо карає GPU за час ініціалізації. Порядок: NVENC > QuickSync > AMF.
    return working[0]


def _encoder_args(encoder: str, crf: int, preset: str) -> tuple[str, list[str]]:
    if encoder == "auto":
        _, label, vargs = detect_best_encoder()
        return label, vargs
    if encoder == "h264_nvenc":
        return "GPU · NVIDIA NVENC", ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(crf), "-b:v", "0"]
    if encoder == "h264_qsv":
        return "GPU · Intel QuickSync", ["-c:v", "h264_qsv", "-global_quality", str(crf)]
    if encoder == "h264_amf":
        return "GPU · AMD AMF", ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
    return "CPU · libx264", ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-threads", "0"]


def build_plan(project: Project, profiles: dict, src: MediaInfo, out_path: str,
               encoder: str = "auto", crf: int = 18, preset: str = "veryfast",
               hwdec: bool = False, video_only: bool = False, out_short: int = 0,
               loudness: bool = False, duck: bool = True) -> ExportPlan:
    fps = src.fps if (src.fps and not math.isnan(src.fps) and 1.0 <= src.fps <= 120.0) else 30.0
    frame = 1.0 / fps
    W, H = src.width, src.height

    out_abs = os.path.abspath(out_path)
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
        pls.append(p)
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

    fc, inputs = [], []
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
            fc.append(f"[0:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo[am]")
        else:
            fc.append(f"[0:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={n_seg}"
                      + "".join(f"[as{i}]" for i in range(n_seg)))
            for i in range(n_seg):
                a, b = bounds[i], bounds[i + 1]
                pad = f",apad=pad_dur={_f(pauses[i].duration)}" if i < len(pauses) else ""
                fc.append(f"[as{i}]atrim=start={_f(a)}:end={_f(b)},asetpts=PTS-STARTPTS{pad}[a{i}]")
            fc.append("".join(f"[a{i}]" for i in range(n_seg)) + f"concat=n={n_seg}:v=0:a=1[am]")
    else:
        fc.append(f"anullsrc=r={SR}:cl=stereo,atrim=0:{_f(total)},asetpts=PTS-STARTPTS[am]")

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
        bw = max(2, int(round(W * r["scale"] / 2.0)) * 2)
        ai_on = bool(getattr(prof, "ai_bg_remove", False) and getattr(prof, "ai_cutout_path", "") and os.path.exists(prof.ai_cutout_path))
        b_src = prof.ai_cutout_path if ai_on else prof.path
        use_key = False if ai_on else prof.key_enabled
        gkey = (b_src, bw, use_key, prof.key_color, prof.intensity, prof.shadows, round(r["rotation"], 2), round(r["trim_start"], 2), round(r["trim_end"], 2), round(r["speed"], 2))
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
        in_args = ["-ss", _f(ts)] if ts > 0.01 else []
        if clip_d is not None and need_src <= clip_d + 0.01:
            # плашка не зациклюється: читаємо лише потрібний шматок, без -stream_loop
            in_args += ["-t", _f(min(need_src, clip_d))]
        else:
            in_args = ["-stream_loop", "-1", *in_args, "-t", _f(need_src)]
        inputs += [*in_args, "-i", path]

        # Обрізаємо прозорі поля (лише без повороту): менше пікселів змішувати — той самий результат
        crop = None
        if b_info and b_info.width and abs(rot) <= 0.01:
            from .bbox import content_bbox
            crop = content_bbox(path, b_info.width, b_info.height, key_en, key_col, key_int, key_sh, ts, te,
                                span=min(need_src, clip_d) if clip_d else need_src)
        # Спершу масштабуємо ВСЮ плашку (як і раніше), потім вирізаємо видиму частину в цілих пікселях:
        # кожен піксель результату ідентичний до необрізаного варіанту, лише без зайвих прозорих полів.
        bh = max(2, int(round(bw * b_info.height / b_info.width / 2.0)) * 2) if (b_info and b_info.width) else None
        geom = None
        chain = [f"fps={_f(fps)}", f"scale={bw}:{bh if bh else -2}:flags=bicubic"]
        if crop and bh:
            k_ = bw / b_info.width  # type: ignore[union-attr]  # bh задано лише коли b_info є
            x0 = int(crop[0] * k_) // 2 * 2
            y0 = int(crop[1] * k_) // 2 * 2
            x1 = min(bw, -(-int(math.ceil((crop[0] + crop[2]) * k_)) // 2) * 2)
            y1 = min(bh, -(-int(math.ceil((crop[1] + crop[3]) * k_)) // 2) * 2)
            if x1 - x0 >= 4 and y1 - y0 >= 4:
                chain.append(f"crop={x1 - x0}:{y1 - y0}:{x0}:{y0}")
                geom = (x0, y0, bw, bh)
        if key_en:
            chain += ["format=yuv444p", ffmpeg_key_chain(key_col, key_int, key_sh)]
        else:
            chain.append("format=yuva420p")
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
                fc.append(f"[{idx}:a]{spd_f}aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                          f"atrim=0:{_f(p.duration)},asetpts=PTS-STARTPTS,adelay={ms}|{ms}[ba{k}]")
                audio_labels.append(f"ba{k}")
            else:
                asplit_lbls = "".join(f"[bag{g_idx}_{j}]" for j in range(len(aud_items)))
                spd_f = f"atempo={_f(max(0.5, min(2.0, spd)))}," if abs(spd - 1.0) > 0.01 else ""
                fc.append(f"[{idx}:a]{spd_f}aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={len(aud_items)}{asplit_lbls}")
                for j, (k, p, S) in enumerate(aud_items):
                    ms = int(round(S * 1000))
                    fc.append(f"[bag{g_idx}_{j}]atrim=0:{_f(p.duration)},asetpts=PTS-STARTPTS,adelay={ms}|{ms}[ba{k}]")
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
        df = min(float(r.get("bg_dim_fade", 0.25) or 0.0), D / 2.2)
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

        # Анімація появи плашки
        anim = r.get("anim_type", "none") or "none"
        ad = min(float(r.get("anim_dur", 0.25) or 0.25), D / 2.2)
        b_chain = [f"trim=0:{_f(D)}", "setpts=PTS-STARTPTS"]
        fi, fo = min(r["fade_in"], D / 2), min(r["fade_out"], D / 2)
        if anim == "fade" and ad > 0.01:
            fi = max(fi, ad); fo = max(fo, ad)
        elif anim in ("slide_up", "slide_down", "pop") and ad > 0.01:
            fi = max(fi, min(ad, 0.2))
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
        fc.append(f"[am]volume='1-0.75*({dk})':eval=frame[amd]")   # −12 дБ під плашкою
        audio_labels[0] = "amd"
    copy_audio = (not video_only) and (not loudness) and (src.has_audio and n_seg == 1 and len(audio_labels) == 1)
    if copy_audio:
        # Видаляємо непотрібне перекодування звуку: пряме копіювання 1:1
        fc = [line for line in fc if not line.startswith("[0:a]aresample=")]
    if video_only:
        a_label = ""
    elif len(audio_labels) > 1:
        fc.append("".join(f"[{l}]" for l in audio_labels)
                  + f"amix=inputs={len(audio_labels)}:normalize=0:duration=first:dropout_transition=0,"
                    f"alimiter=limit=0.98[aout]")
        a_label = "aout"
    else:
        a_label = audio_labels[0]
    if loudness and not video_only:
        # гучність як рекомендують платформи коротких відео: −14 LUFS, піки не вище −1,5 dBTP
        fc.append(f"[{a_label}]loudnorm=I=-14:TP=-1.5:LRA=11,aresample={SR}[aln]")
        a_label = "aln"
    if out_short and min(W, H) > out_short:
        # пресет «Чернетка»: менша сторона = out_short (масштаб наприкінці — геометрія плашок не змінюється)
        sc = f"scale=-2:{out_short}" if H < W else f"scale={out_short}:-2"
        fc.append(f"[{cur}]{sc}:flags=bicubic,format=yuv420p[vout]")
    else:
        fc.append(f"[{cur}]format=yuv420p[vout]")

    # --- 6. кодек ---
    enc_label, venc = _encoder_args(encoder, crf, preset)

    fd, script = tempfile.mkstemp(suffix=".txt", prefix="bs_filter_"); os.close(fd)
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(";\n".join(fc))
    fcflag = ["-/filter_complex", script] if _supports_new_fc_flag() else ["-filter_complex_script", script]
    meta_flags = ["-map_metadata", "0", "-map_metadata:s:v", "0:s:v:0"]
    if src.has_audio:
        meta_flags += ["-map_metadata:s:a", "0:s:a:0"]
    if video_only:
        a_map = ["-an"]
    elif copy_audio:
        a_map = ["-map", "0:a", "-c:a", "copy"]
    else:
        a_map = ["-map", f"[{a_label}]", "-c:a", "aac", "-b:a", "192k", "-ar", str(SR)]
    args = [find_tool("ffmpeg"), "-y", "-nostdin", "-hide_banner", "-nostats", "-progress", "pipe:1",
            *(["-hwaccel", "auto"] if hwdec else []), "-i", project.video_path, *inputs, *fcflag,
            "-map", "[vout]", *a_map, *meta_flags, *venc,
            "-r", _f(fps), "-pix_fmt", "yuv420p",
            "-t", _f(total), *([] if video_only else ["-movflags", "+faststart+use_metadata_tags"]), out_path]
    return ExportPlan(args, total, script, enc_label, inputs=list(inputs), fc_lines=list(fc),
                      audio_label="" if copy_audio else a_label)


_AUDIO_LABEL = re.compile(r"^(as\d+|a\d+|am|amd|aln|ba\d+|bag\d+_\d+|aout)$")


def _is_audio_line(line: str) -> bool:
    """Рядок filter_complex, усі вихідні мітки якого — аудіо."""
    m = re.search(r"((?:\[[^\]]+\])+)\s*$", line)
    if not m:
        return False
    labels = re.findall(r"\[([^\]]+)\]", m.group(1))
    return bool(labels) and all(_AUDIO_LABEL.match(x) for x in labels)


def run_export(plan: ExportPlan, on_progress=None, cancel_event: threading.Event | None = None) -> None:
    """Блокуюча функція: запускати в окремому потоці. on_progress(0..1)."""
    t0 = time.perf_counter()
    try:
        _run_export(plan, on_progress, cancel_event)
    finally:
        if _TIMING is not None:
            _TIMING.append((time.perf_counter() - t0, "RENDER " + " ".join(map(str, plan.args))[:220]))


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
        try: os.remove(plan.script_path)
        except OSError: pass


def _probe_h264_keyframes(path: str) -> tuple[bool, list[float], int]:
    """Повертає (is_h264, sorted_keyframes, audio_sample_rate) — ОДНИМ запуском ffprobe."""
    import json
    try:
        r = _timed_cmd([find_tool("ffprobe"), "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,sample_rate:packet=pts_time,flags",
                        "-select_streams", "v:0", "-of", "json", path])
        d = json.loads(r.stdout or "{}")
        vs = [s_ for s_ in d.get("streams", []) if s_.get("codec_type") == "video"]
        if not vs or "h264" not in str(vs[0].get("codec_name", "")).lower():
            return False, [], SR
        kfs = sorted({float(p_["pts_time"]) for p_ in d.get("packets", [])
                      if "K" in str(p_.get("flags", "")) and p_.get("pts_time") not in (None, "N/A")})
        asr = SR
        try:
            ra = probe(path)   # кешований
            if ra.has_audio:
                r2 = _timed_cmd([find_tool("ffprobe"), "-v", "error", "-select_streams", "a:0",
                                 "-show_entries", "stream=sample_rate", "-of", "csv=p=0", path])
                asr = int((r2.stdout or "").strip().splitlines()[0]) if (r2.stdout or "").strip() else SR
        except Exception:
            pass
        return True, kfs, asr
    except Exception:
        return False, [], SR


class SmartNotApplicable(Exception):
    """Smart Copy тут не дасть виграшу — використовуйте звичайний експорт."""


def smart_export(project: Project, profiles: dict, src: MediaInfo, out_path: str,
                 on_progress=None, cancel_event: threading.Event | None = None, loudness: bool = False) -> str:
    """Розумний турбо-експорт: копіює чисті ділянки без перекодування (-c copy) і рендерить лише зони з плашками.
    Повертає назву використаного кодера.
    """
    import copy
    import shutil
    frame = 1.0 / (src.fps or 30.0)
    pls = [p for p in project.placements
           if profiles.get(p.profile_id) and os.path.exists(profiles[p.profile_id].path)
           and p.duration > 0 and p.start < src.duration - frame]

    # На коротких відео (< 45с) або при щільному заповненні (> 3 плашок) прямий 1-прохідний експорт швидший без зайвого аналізу
    if src.duration < 20.0 or len(pls) > 6 or not pls:
        raise SmartNotApplicable()

    is_h264, kfs, _asr = _probe_h264_keyframes(project.video_path)
    if not is_h264 or len(kfs) < 3:
        raise SmartNotApplicable()

    # Межі брудних інтервалів у часі вихідного відео
    raw_dirty = []
    for p in pls:
        a = max(0.0, p.start - 0.05)
        b = min(src.duration, p.start + (0.05 if p.mode == PAUSE else p.duration + 0.05))
        raw_dirty.append((a, b))

    # Розширюємо до найближчих ключових кадрів
    bounds = sorted(set(kfs + [0.0, src.duration]))
    dirty = []
    for a, b in raw_dirty:
        kf_a = max([k for k in bounds if k <= a + 1e-4] or [0.0])
        kf_b = min([k for k in bounds if k >= b - 1e-4] or [src.duration])
        if kf_b > kf_a:
            dirty.append((kf_a, kf_b))

    dirty.sort()
    merged: list = []
    for a, b in dirty:
        if merged and a <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    dirty_dur = sum(b - a for a, b in merged)
    # Smart Copy має сенс, коли є що копіювати: кожен шматок коштує кілька запусків ffmpeg
    if dirty_dur >= src.duration * 0.72 or (src.duration - dirty_dur) < 30.0:
        raise SmartNotApplicable()

    # Будуємо послідовність чистих і брудних сегментів
    segments = []  # (a, b, is_dirty)
    cur = 0.0
    for a, b in merged:
        if a > cur + 0.05:
            segments.append((cur, a, False))
        segments.append((a, b, True))
        cur = b
    if cur < src.duration - 0.05:
        segments.append((cur, src.duration, False))

    _, enc_label, _ = detect_best_encoder()
    ff = find_tool("ffmpeg")
    tmp_dir = tempfile.mkdtemp(prefix="bs_smart_")
    seg_files = []
    try:
        n = len(segments)
        # 1. Ріжемо ВІДЕО по ключових кадрах одним проходом (сегмент-муксер): без дублювання кадрів на стиках.
        cut_times = [a for a, _, _ in segments[1:]]
        pattern = os.path.join(tmp_dir, "part_%03d.ts")
        r = _timed_cmd([ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", project.video_path,
                     "-map", "0:v:0", "-c", "copy", "-f", "segment", "-segment_format", "mpegts",
                     "-segment_times", ",".join(_f(max(0.0, t - 0.002)) for t in cut_times),
                     "-reset_timestamps", "1", pattern])
        parts = sorted(f for f in os.listdir(tmp_dir) if f.startswith("part_"))
        if r.returncode != 0 or len(parts) != n:
            raise SmartNotApplicable()
        for idx, (a, b, is_dirty) in enumerate(segments):
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Експорт скасовано")
            part = os.path.join(tmp_dir, parts[idx])
            if not is_dirty:
                seg_files.append(part)
                if on_progress:
                    on_progress((idx + 1) / (n + 0.5))
                continue
            # тривалість шматка відома з меж ключових кадрів — без зайвого запуску ffprobe
            sub_info = MediaInfo(duration=max(frame, b - a), width=src.width, height=src.height,
                                 fps=src.fps, has_audio=False, has_video=True)
            sub_pls = []
            for p in pls:
                if p.mode == PAUSE:
                    if a - 0.05 <= p.start <= b + 0.05:
                        cp = copy.deepcopy(p); cp.start = max(0.0, min(sub_info.duration - 0.04, p.start - a))
                        sub_pls.append(cp)
                else:
                    if p.start + p.duration > a + 0.02 and p.start < b - 0.02:
                        cp = copy.deepcopy(p)
                        s0 = max(0.0, p.start - a)
                        e0 = min(sub_info.duration, p.start + p.duration - a)
                        cp.start = s0; cp.duration = max(0.05, e0 - s0)
                        sub_pls.append(cp)
            seg_ts = os.path.join(tmp_dir, f"seg_{idx:03d}.ts")
            # одразу в MPEG-TS і лише відео (звук — окремим проходом): на один запуск ffmpeg менше
            plan = build_plan(Project(video_path=part, placements=sub_pls), profiles, sub_info, seg_ts,
                              encoder="auto", video_only=True)
            run_export(plan, lambda v, i=idx: on_progress((i + v) / (n + 0.5)) if on_progress else None, cancel_event)
            seg_files.append(seg_ts)

        lst = os.path.join(tmp_dir, "concat.txt")
        with open(lst, "w", encoding="utf-8") as fh:
            for sf in seg_files:
                safe_p = sf.replace("\\", "/").replace("'", "\\'")
                fh.write(f"file '{safe_p}'\n")

        meta_flags = ["-map_metadata", "1", "-map_metadata:s:v", "1:s:v:0"]
        if src.has_audio:
            meta_flags += ["-map_metadata:s:a", "1:s:a:0"]
        # Звук НЕ склеюємо зі шматків (кожен AAC-шматок додає ~21 мс затримки -> розсинхрон до 0,2 с).
        # Натомість рахуємо всю звукову доріжку одним проходом — це дешево і точно.
        full = build_plan(project, profiles, src, os.path.join(tmp_dir, "unused.mp4"), encoder="libx264",
                          loudness=loudness)
        try: os.remove(full.script_path)
        except OSError: pass
        audio_args = []
        if src.has_audio or full.audio_label:
            if full.audio_label:
                a_fc = [l for l in (full.fc_lines or []) if _is_audio_line(l)]
                a_script = os.path.join(tmp_dir, "audio_fc.txt")
                with open(a_script, "w", encoding="utf-8") as fh:
                    fh.write(";\n".join(a_fc))
                a_out = os.path.join(tmp_dir, "audio.m4a")
                fcflag = ["-/filter_complex", a_script] if _supports_new_fc_flag() else ["-filter_complex_script", a_script]
                ra = _timed_cmd([ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", project.video_path,
                              *(full.inputs or []), *fcflag, "-map", f"[{full.audio_label}]", "-vn",
                              "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-t", _f(full.total_duration), a_out])
                if ra.returncode != 0:
                    raise RuntimeError(ra.stderr or "Помилка аудіо")
                audio_args = ["-i", a_out]
                a_map = ["-map", "2:a"]
            else:
                a_map = ["-map", "1:a"]        # оригінальний звук 1:1
        else:
            a_map = []
        rcat = _timed_cmd([ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-f", "concat", "-safe", "0", "-i", lst, "-i", project.video_path, *audio_args,
                        "-map", "0:v", *a_map,
                        "-c", "copy", *meta_flags, "-movflags", "+faststart+use_metadata_tags", out_path])
        if rcat.returncode != 0:
            raise RuntimeError(rcat.stderr or "Помилка зшивання сегментів")
        if on_progress:
            on_progress(1.0)
        return f"{enc_label} · Smart Copy"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _validate_output(path: str, expected: float) -> bool:
    try:
        info = probe(path)
        return info.has_video and abs(info.duration - expected) <= max(0.35, expected * 0.01)
    except Exception:
        return False


_TIMING: list | None = None


def _timed_cmd(args):
    t0 = time.perf_counter(); r = run_cmd(args)
    if _TIMING is not None:
        _TIMING.append((time.perf_counter() - t0, " ".join(map(str, args))[:220]))
    return r


def _write_timing_log(label: str, total: float):
    """Журнал останнього експорту: logs/last_export.log поруч із програмою (для діагностики швидкості)."""
    try:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        d = os.path.join(root, "logs"); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "last_export.log"), "w", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {label}  total {total:.1f}s\n")
            for dt, cmd in sorted(_TIMING or [], reverse=True)[:25]:
                fh.write(f"{dt:7.2f}s  {cmd}\n")
    except Exception:
        pass


def _export_one_impl(project: Project, profiles: dict, src: MediaInfo, out_path: str,
               on_progress=None, cancel_event: threading.Event | None = None,
               smart: bool = True, encoder: str = "auto", draft: bool = False, loudness: bool = False) -> str:
    """Єдина точка експорту одного відео.

    1) Smart Copy (чисті ділянки копіюються без перекодування) — якщо застосовний;
       результат перевіряється (тривалість), інакше — звичайний експорт.
    2) Звичайний експорт з апаратним декодуванням (-hwaccel auto); при помилці — повтор без нього.
    Повертає підпис використаного кодера.
    """
    pauses = sum(p.duration for p in project.placements if p.mode == PAUSE
                 and profiles.get(p.profile_id) and p.start < src.duration)
    expected = src.duration + pauses

    def cancelled():
        return cancel_event is not None and cancel_event.is_set()

    if smart and not draft:
        try:
            label = smart_export(project, profiles, src, out_path, on_progress, cancel_event, loudness=loudness)
            if not _validate_output(out_path, expected):
                raise RuntimeError("smart copy validation failed")
            return label
        except SmartNotApplicable:
            pass
        except Exception:
            if cancelled():
                raise RuntimeError("Експорт скасовано") from None
            _log.warning("Smart Copy не вдався, переходимо до звичайного експорту", exc_info=True)
    last_err: Exception | None = None
    for hw in (True, False):
        try:
            plan = build_plan(project, profiles, src, out_path, encoder=encoder, hwdec=hw,
                              out_short=720 if draft else 0, loudness=loudness)
            run_export(plan, on_progress, cancel_event)
            return plan.encoder_label + (" · HW decode" if hw else "") + (" · Чернетка 720p" if draft else "")
        except Exception as e:
            last_err = e
            if cancelled():
                raise
            _log.warning("Експорт (hwdec=%s) не вдався: %s", hw, str(e)[-400:])
    raise last_err or RuntimeError("Експорт не вдався")


def export_one(project: Project, profiles: dict, src: MediaInfo, out_path: str,
               on_progress=None, cancel_event: threading.Event | None = None,
               smart: bool = True, encoder: str = "auto", draft: bool = False, loudness: bool = False) -> str:
    global _TIMING
    _TIMING = []
    t0 = time.perf_counter()
    label = "?"
    try:
        label = _export_one_impl(project, profiles, src, out_path, on_progress, cancel_event, smart, encoder, draft, loudness)
        return label
    finally:
        _write_timing_log(label, time.perf_counter() - t0)
        _log.info("Експорт %s: %s за %.1f с", os.path.basename(out_path), label, time.perf_counter() - t0)
        _TIMING = None
