"""Пакетний експорт: кожне відео отримує свої появи; на GPU — кілька відео паралельно."""
from __future__ import annotations
import functools
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from .models import Project, PAUSE
from .mediacache import is_cached
from .probe import PAUSES_KEY, is_probed, probe, find_speech_pauses
from .pattern import auto_fill_profile
from .timing import clip_play_length
from .exporter import export_one, active_encoder
from .applog import get_logger

_log = get_logger(__name__)


def safe_filename(name: str, fallback: str = "video") -> str:
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip().strip(". ")
    return n[:80].rstrip(". ") or fallback


def unique_out_path(folder: str, base: str, used: set) -> str:
    n, cand = 1, base
    while True:
        path = os.path.join(folder, cand + ".mp4")
        key = os.path.normcase(os.path.abspath(path))
        if key not in used and not os.path.exists(path):
            used.add(key)
            return path
        n += 1
        cand = f"{base}_{n}"


_WORKERS_OVERRIDE = 0          # Налаштування → Експорт → «Паралельно»: 0 — авто


def set_workers_override(n: int) -> None:
    global _WORKERS_OVERRIDE
    _WORKERS_OVERRIDE = max(0, min(4, int(n or 0)))


@functools.lru_cache(maxsize=1)
def nvenc_session_limit() -> int:
    """Скільки кодувань NVENC одночасно дозволяє драйвер GeForce: з 530.xx — 8, з 522.xx — 5, раніше — 3
    (Quadro/RTX A — без ліміту, беремо 8). Немає nvidia-smi — 3 (безпечно для будь-якого драйвера)."""
    import shutil
    from .probe import run_cmd
    exe = shutil.which("nvidia-smi") or os.path.join(os.environ.get("SYSTEMROOT", "C:/Windows"), "System32", "nvidia-smi.exe")
    try:
        r = run_cmd([exe, "--query-gpu=name,driver_version", "--format=csv,noheader"])
        name, ver = [x.strip() for x in (r.stdout or "").splitlines()[0].split(",")[:2]]
        major = int(ver.split(".")[0])
    except Exception:
        return 3
    if "quadro" in name.lower() or " rtx a" in name.lower():
        return 8
    lim = 8 if major >= 530 else 5 if major >= 522 else 3
    _log.info("NVENC: %s, драйвер %s — до %d кодувань одночасно", name, ver, lim)
    return lim


def auto_workers() -> int:
    """Скільки відео експортувати одночасно. NVENC: 2–4 (ліміт сесій драйвера мінус запас, і не більше
    половини ядер — фільтри плашки рахує процесор). QuickSync / AMF — 2. libx264 і так займає всі ядра — 1."""
    try:
        name, label = active_encoder()[:2]
    except Exception:
        name, label = "", ""
    if name == "h264_nvenc":
        cpu = os.cpu_count() or 4
        return max(2, min(4, nvenc_session_limit() - 1, cpu // 2))
    return 2 if label.startswith("GPU") else 1


def default_workers() -> int:
    """Паралельність експорту: ручне значення з налаштувань або авто (auto_workers)."""
    return _WORKERS_OVERRIDE or auto_workers()


def render_name(template: str, video_path: str, profile_names: list, index: int) -> str:
    """Шаблон назви: {video} — назва відео, {profile} — профілі через «+», {n} — номер у пачці."""
    stem = Path(video_path).stem
    prof = "+".join(profile_names) if profile_names else ""
    t = (template or "{profile}").strip()
    if "{profile}" in t and not prof:
        t = t.replace("{profile}", "banners")
    name = t.replace("{video}", stem).replace("{profile}", prof).replace("{n}", str(index + 1))
    return safe_filename(name, stem + "_banners")


def will_autofill(f, saved_map, used_profs, keep_empty=frozenset()) -> bool:
    """Чи розставить експорт плашки на цьому відео сам: власних появ немає, користувач його не очищав
    (keep_empty — відео, з яких плашки видалили: вони йдуть без плашок) і є профіль для автозаповнення."""
    return not saved_map.get(f) and f not in keep_empty and bool(used_profs)


def files_without_banners(files, saved_map, used_profs, keep_empty=frozenset()) -> list:
    """Відео, які буде експортовано без жодної плашки (для попередження перед експортом)."""
    return [f for f in files if not saved_map.get(f) and not will_autofill(f, saved_map, used_profs, keep_empty)]


def plan_jobs(files, saved_map, used_profs, profs, folder, name_template: str = "{profile}", keep_empty=frozenset(),
              numbers=None):
    """Список (src, out, project, info). Імена файлів визначаються тут, послідовно, щоб не було колізій.
    keep_empty — відео, з яких користувач видалив плашки: експортуються без плашок (без автозаповнення).
    numbers — номери відео в пачці для {n} (повтор невдалих: номер лишається тим самим)."""
    used_names: set = set()
    jobs: list = []
    pauses: dict[str, list[float]] = {}

    def silence(path: str) -> list[float]:          # паузи мовлення — один раз на відео
        if path not in pauses:
            pauses[path] = find_speech_pauses(path)
        return pauses[path]

    need = [f for f in files if will_autofill(f, saved_map, used_profs, keep_empty)] \
        if any(getattr(p, "auto_smart_pause", True) for p in used_profs) else []
    prefetch(files, need)                          # паралельно й у кеш: цикл нижче лише читає готове
    for f in files:
        try:
            info = probe(f)
        except Exception:
            # пошкоджений файл не зриває всю пачку: помилка буде лише в його рядку (див. run_batch)
            _log.warning("Не вдалося прочитати %s", Path(f).name, exc_info=True)
            base = render_name(name_template, f, [], numbers[len(jobs)] if numbers else len(jobs))
            jobs.append((f, unique_out_path(folder, base, used_names), Project(video_path=f), None))
            continue
        if saved_map.get(f):
            pls = saved_map[f]
        elif f in keep_empty:
            pls = []
        else:
            pls = []
            for up in used_profs:
                busy = [(p.start, p.duration) for p in pls if p.mode == PAUSE]
                new = fill_profile_on_video(up, f, info.duration, silence=silence, busy=busy)
                if not new:
                    _log.warning("Автозаповнення: «%s» не поміщається на %s", up.name, Path(f).name)
                pls.extend(new)
        pnames = [profs[pid].name for pid in dict.fromkeys(p.profile_id for p in pls) if pid in profs]
        base = render_name(name_template, f, pnames, numbers[len(jobs)] if numbers else len(jobs))
        jobs.append((f, unique_out_path(folder, base, used_names), Project(video_path=f, placements=pls), info))
    return jobs


def is_analyzed(path: str, silence: bool) -> bool:
    """Чи відповість кеш без запуску FFmpeg (відомості про відео і, якщо треба, паузи мовлення)."""
    if not is_probed(path):
        return False
    return not silence or not probe(path).has_audio or is_cached("pauses", path, PAUSES_KEY)


ANALYSIS_WORKERS = max(2, min(4, (os.cpu_count() or 2) // 2))


def prefetch(files, silence_files=(), on_done=None) -> None:
    """Прочитати відомості про відео (ffprobe) і паузи мовлення наперед, кілька файлів одночасно: результат лягає
    в кеш (core.probe, core.mediacache), далі probe() і find_speech_pauses() відповідають миттєво. Помилки тут не важливі —
    їх побачить той, хто справді читатиме файл. on_done(готово, усього) — з робочих потоків."""
    quiet = set(silence_files)
    todo = list(dict.fromkeys([*files, *silence_files]))
    if not todo:
        return
    lock, done = threading.Lock(), [0]

    def one(f):
        try:
            probe(f)
            if f in quiet:
                find_speech_pauses(f)
        except Exception:
            _log.debug("prefetch: %s", f, exc_info=True)
        with lock:
            done[0] += 1
            n = done[0]
        if on_done:
            on_done(n, len(todo))

    with ThreadPoolExecutor(max_workers=min(ANALYSIS_WORKERS, len(todo))) as ex:
        list(ex.map(one, todo))


def fill_profile_on_video(prof, video_path: str, duration: float | None = None, silence=None,
                          busy=None) -> list:
    """«На всю довжину відео» для ОДНОГО відео з налаштуваннями діалогу «Додати на відео», збереженими в профілі
    (режим, тривалість, перша поява, крок, розумна пауза ± с), за довжиною й паузами мовлення САМЕ цього
    відео. Спільне для кнопки/перетягування в редакторі (кожне відео пачки) і для автозаповнення під час експорту.
    silence(path) -> паузи мовлення (кешування — на боці викликача).
    busy — (start, duration) Pause інших плашок, що вже стоять на цьому відео."""
    dur = duration if duration is not None else probe(video_path).duration
    smart = bool(getattr(prof, "auto_smart_pause", True))
    spts = (silence or find_speech_pauses)(video_path) if smart else None
    return auto_fill_profile(prof, dur, getattr(prof, "auto_mode", PAUSE), silence_points=spts,
                             snap_radius=float(getattr(prof, "auto_snap_radius", 1.5)) if smart else 0.0,
                             max_duration=_clip_len(prof), busy=busy)


def _clip_len(prof) -> float | None:
    try:
        raw = probe(prof.path).duration
    except Exception:
        return None
    return clip_play_length(raw, prof.trim_start, prof.trim_end, prof.speed)


def run_batch(jobs, profs, progress, cancel: threading.Event, workers: int | None = None,
              item_cb=None, draft: bool = False, loudness: bool = False):
    """progress(fraction, message); item_cb(index, fraction, state) — state: 'work' | 'done' | 'error: ...'.
    Кидає RuntimeError із переліком невдалих файлів наприкінці."""
    workers = max(1, workers or default_workers())
    n = len(jobs)
    frac = [0.0] * n
    lock = threading.Lock()
    done = [0]

    def report(i, v, name):
        with lock:
            frac[i] = v
            total = sum(frac) / n
        progress(total, f"Експорт [{done[0]}/{n} готово] · {name}")
        if item_cb:
            item_cb(i, v, "work")

    def one(i, job):
        src, out, pr, info = job
        if cancel.is_set():
            raise RuntimeError("скасовано")
        name = Path(src).name
        if info is None:                           # plan_jobs не зміг прочитати файл — покажемо причину
            info = probe(src)
        label = export_one(pr, profs, info, out, lambda v: report(i, v, name), cancel, draft=draft, loudness=loudness)
        with lock:
            done[0] += 1
        report(i, 1.0, name)
        if item_cb:
            item_cb(i, 1.0, "done: " + label)

    errors = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(one, i, j): (i, j) for i, j in enumerate(jobs)}
        for fu in as_completed(futs):
            try:
                fu.result()
            except Exception as e:
                if cancel.is_set():
                    raise RuntimeError("скасовано") from None
                errors.append(f"{Path(futs[fu][1][0]).name}: {str(e)[-200:]}")
                _log.error("Пакет: %s не експортовано", Path(futs[fu][1][0]).name, exc_info=True)
                if item_cb:
                    item_cb(futs[fu][0], 0.0, "error: " + str(e)[-160:])
    if errors:
        raise RuntimeError(f"Не вдалося експортувати {len(errors)} з {n}:\n" + "\n".join(errors))
