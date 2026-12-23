import json
import subprocess
import shutil
import sys
import threading
from dataclasses import dataclass
from typing import Any
from .applog import get_logger

_log = get_logger(__name__)

_NOWIN: dict[str, Any] = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
# + BELOW_NORMAL_PRIORITY_CLASS: легкі копії для прев'ю й мініатюри поступаються аналізу, експорту та інтерфейсу
_NOWIN_LOW: dict[str, Any] = {"creationflags": 0x08000000 | 0x00004000} if sys.platform == "win32" else {}


def run_cmd(args, low: bool = False):
    """subprocess.run, що працює і без консолі (pythonw): stdin/stdout/stderr задані явно.
    low — знижений пріоритет: фонова робота, на яку ніхто не чекає."""
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf-8", errors="replace", **(_NOWIN_LOW if low else _NOWIN))


def find_tool(name: str) -> str:
    """ffmpeg/ffprobe: поруч із програмою (bin/), інакше з PATH."""
    import os
    exe = name + (".exe" if sys.platform == "win32" else "")
    roots = [os.path.dirname(os.path.abspath(sys.argv[0])), getattr(sys, "_MEIPASS", ""),
             os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "_internal")]
    for r in roots:
        here = os.path.join(r, "bin", exe)
        if r and os.path.exists(here):
            return here
    p = shutil.which(name)
    if not p:
        raise RuntimeError(f"{name} не знайдено. Покладіть {exe} у папку bin/ поруч із програмою.")
    return p


@dataclass
class MediaInfo:
    duration: float; width: int; height: int; fps: float; has_audio: bool; has_video: bool
    audio_codec: str = ""
    video_codec: str = ""


def _frac(s: str) -> float:
    try:
        a, b = s.split("/"); return float(a) / float(b) if float(b) else 0.0
    except Exception:
        return float(s or 0)


_PROBE_CACHE: dict = {}
_DISK: dict[str, list] | None = None          # %APPDATA%/BannerStudio/probecache.json: «шлях|розмір|mtime» → поля
_DISK_MAX = 2000
_DISK_LOCK = threading.Lock()
_DISK_PATH: str | None = None                 # тести підставляють свій файл


def _disk_file() -> str:
    if _DISK_PATH:
        return _DISK_PATH
    from .store import app_dir
    return str(app_dir() / "probecache.json")


def _disk() -> dict[str, list]:
    global _DISK
    if _DISK is None:
        try:
            with open(_disk_file(), encoding="utf-8") as f:
                d = json.load(f)
            _DISK = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            _DISK = {}
    return _DISK


def is_probed(path: str) -> bool:
    """Чи відповість probe() без запуску ffprobe."""
    import os
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key in _PROBE_CACHE:
        return True
    with _DISK_LOCK:
        row = _disk().get(f"{key[0]}|{key[1]}|{key[2]}")
    return isinstance(row, list) and len(row) == 8


def _disk_put(k: str, info: MediaInfo) -> None:
    from . import fsutil
    with _DISK_LOCK:
        d = _disk()
        d[k] = [info.duration, info.width, info.height, info.fps, info.has_audio, info.has_video,
                info.audio_codec, info.video_codec]
        while len(d) > _DISK_MAX:                     # найстаріші записи — першими (порядок вставки)
            d.pop(next(iter(d)))
        text = json.dumps(d, ensure_ascii=False)
    fsutil.write_text(_disk_file(), text)


def probe(path: str) -> MediaInfo:
    """ffprobe з кешем (шлях + розмір + час зміни) у пам'яті й на диску: на Windows кожен запуск ffprobe
    коштує ~0,1–1,5 с, а те саме відео після перезапуску програми більше не пробується."""
    import os
    import copy
    import time
    try:
        st = os.stat(path); key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    except OSError:
        key = None
    if key and key in _PROBE_CACHE:
        return copy.copy(_PROBE_CACHE[key])
    dk = f"{key[0]}|{key[1]}|{key[2]}" if key else ""
    if key:
        with _DISK_LOCK:
            row = _disk().get(dk)
        if isinstance(row, list) and len(row) == 8:       # старі записи (без кодеків) — пробуємо заново
            try:
                info = MediaInfo(float(row[0]), int(row[1]), int(row[2]), float(row[3]), bool(row[4]), bool(row[5]),
                                 str(row[6]), str(row[7]))
                _PROBE_CACHE[key] = copy.copy(info)
                return info
            except (TypeError, ValueError):
                pass
    t0 = time.perf_counter()
    info = _probe_uncached(path)
    _log.info("probe %s: %.2f с", os.path.basename(path), time.perf_counter() - t0)
    if key:
        if len(_PROBE_CACHE) > 256: _PROBE_CACHE.clear()
        _PROBE_CACHE[key] = copy.copy(info)
        _disk_put(dk, info)
    return info


def _probe_uncached(path: str) -> MediaInfo:
    r = run_cmd([find_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path])
    if r.returncode or not r.stdout:
        raise RuntimeError((r.stderr or "").strip() or "ffprobe не повернув даних (невідомий формат файлу?)")
    d = json.loads(r.stdout)
    # обкладинка (attached_pic) — не відеодоріжка: інакше аудіофайл із картинкою виглядав би як відео
    v = next((s for s in d["streams"] if s["codec_type"] == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    dur = float(d["format"].get("duration") or (v or {}).get("duration") or 0)
    w, h = (int(v["width"]), int(v["height"])) if v else (0, 0)
    if v:  # метадані повороту: кадр показується повернутим, FFmpeg автоматично повертає його при обробці
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd: rot = int(round(float(sd["rotation"])))
        rot = int(v.get("tags", {}).get("rotate", rot) or rot)
        if abs(rot) % 180 == 90: w, h = h, w
    return MediaInfo(dur, w, h,
                     (_frac(v.get("avg_frame_rate", "0/1")) or _frac(v.get("r_frame_rate", "25/1"))) if v else 0.0,
                     a is not None, v is not None, str((a or {}).get("codec_name") or ""),
                     str((v or {}).get("codec_name") or ""))


NOISE_DB, MIN_SILENCE_S = -32, 0.20
PAUSES_KEY = f"{NOISE_DB}|{MIN_SILENCE_S}"      # ключ кешу для типових параметрів


def find_speech_pauses(path: str, noise_db: int = NOISE_DB, min_dur: float = MIN_SILENCE_S) -> list[float]:
    """Знаходить природні паузи в мовленні (середини тиші) через FFmpeg silencedetect.
    Результат кешується на диску (mediacache): повторний аналіз того самого файлу миттєвий."""
    from .mediacache import cached
    try:
        if not probe(path).has_audio:
            return []
        return list(cached("pauses", path, lambda: _speech_pauses_uncached(path, noise_db, min_dur),
                           f"{noise_db}|{min_dur}"))
    except Exception:
        return []


def _speech_pauses_uncached(path: str, noise_db: int, min_dur: float) -> list[float]:
    import os
    import time
    t0 = time.perf_counter()
    r = run_cmd([find_tool("ffmpeg"), "-v", "info", "-nostats", "-nostdin", "-i", path,
                 "-map", "0:a:0", "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}", "-f", "null", "-"])
    if r.returncode:
        raise RuntimeError((r.stderr or "")[-300:])
    pts = parse_silences(r.stderr or "")
    _log.info("Паузи мовлення %s: %d за %.2f с", os.path.basename(path), len(pts), time.perf_counter() - t0)
    return pts


def parse_silences(text: str) -> list[float]:
    """Середини тиші з журналу silencedetect. Пари складаються по порядку рядків: початок може бути від'ємним
    (зсув AAC на старті), а остання тиша — без кінця, тож окремі списки початків і кінців роз'їжджались."""
    import re
    pts: list[float] = []
    start: float | None = None
    for what, num in re.findall(r"silence_(start|end):\s*(-?[\d.]+)", text):
        if what == "start":
            start = max(0.0, float(num))
        elif start is not None:
            pts.append(round((start + float(num)) / 2.0, 2))
            start = None
    return pts
