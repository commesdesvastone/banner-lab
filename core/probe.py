import json
import subprocess
import shutil
import sys
from dataclasses import dataclass
from typing import Any

_NOWIN: dict[str, Any] = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def run_cmd(args):
    """subprocess.run, що працює і без консолі (pythonw): stdin/stdout/stderr задані явно."""
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf-8", errors="replace", **_NOWIN)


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


def _frac(s: str) -> float:
    try:
        a, b = s.split("/"); return float(a) / float(b) if float(b) else 0.0
    except Exception:
        return float(s or 0)


_PROBE_CACHE: dict = {}


def probe(path: str) -> MediaInfo:
    """ffprobe з кешем (шлях + розмір + час зміни): на Windows кожен запуск ffprobe коштує ~0,1–1,5 с."""
    import os
    import copy
    try:
        st = os.stat(path); key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    except OSError:
        key = None
    if key and key in _PROBE_CACHE:
        return copy.copy(_PROBE_CACHE[key])
    info = _probe_uncached(path)
    if key:
        if len(_PROBE_CACHE) > 256: _PROBE_CACHE.clear()
        _PROBE_CACHE[key] = copy.copy(info)
    return info


def _probe_uncached(path: str) -> MediaInfo:
    r = run_cmd([find_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path])
    if r.returncode or not r.stdout:
        raise RuntimeError((r.stderr or "").strip() or "ffprobe не повернув даних (невідомий формат файлу?)")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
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
                     a is not None, v is not None)


def find_speech_pauses(path: str, noise_db: int = -32, min_dur: float = 0.20) -> list[float]:
    """Знаходить природні паузи в мовленні (середини тиші) через FFmpeg silencedetect."""
    import re
    try:
        r = run_cmd([
            find_tool("ffmpeg"), "-v", "info", "-nostdin", "-i", path,
            "-vn", "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
            "-f", "null", "-"
        ])
        text = r.stderr or ""
        starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", text)]
        ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", text)]
        pts = []
        for s, e in zip(starts, ends, strict=False):   # остання тиша може не мати кінця
            pts.append(round((s + e) / 2.0, 2))
        return pts
    except Exception:
        return []


def find_scene_cuts(path: str, threshold: float = 0.35) -> list[float]:
    """Моменти зміни сцени (монтажні склейки) через фільтр select(scene). Аналіз на зменшеній копії кадру."""
    import re
    try:
        r = run_cmd([find_tool("ffmpeg"), "-v", "info", "-nostdin", "-i", path, "-an",
                     "-vf", f"scale=160:-2,select='gt(scene\\,{threshold})',showinfo", "-f", "null", "-"])
        return sorted({round(float(x), 2) for x in re.findall(r"pts_time:([\d.]+)", r.stderr or "")})
    except Exception:
        return []
