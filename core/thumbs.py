"""Мініатюри для бібліотеки плашок і черги відео (PNG у кеші, ключ = файл + налаштування)."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
from .chroma import ffmpeg_key_chain
from .probe import find_tool, probe, run_cmd
from .store import app_dir


def _thumb_dir() -> Path:
    d = app_dir() / "thumbs"; d.mkdir(parents=True, exist_ok=True); return d


def thumb_path(src: str, tag: str) -> Path:
    st = os.stat(src)
    h = hashlib.sha1(f"{os.path.abspath(src)}|{st.st_size}|{int(st.st_mtime)}|{tag}|v1".encode()).hexdigest()[:16]
    return _thumb_dir() / f"{h}.png"


def make_thumb(src: str, width: int = 192, key: tuple | None = None, at: float = 0.4) -> str | None:
    """Кадр з `at` частки тривалості. key=(color, intensity, shadows) — прибрати фон (PNG з прозорістю).
    Повертає шлях до PNG або None. Блокуюча — викликати у фоні."""
    try:
        tag = f"{width}|{at}|{key}"
        out = thumb_path(src, tag)
        if out.exists() and out.stat().st_size > 100:
            return str(out)
        info = probe(src)
        t = max(0.0, min(info.duration - 0.05, info.duration * at)) if info.duration else 0.0
        vf = [f"scale={width}:-2:flags=bicubic"]
        if key:
            vf += ["format=yuv444p", ffmpeg_key_chain(*key)]
        vf.append("format=rgba")
        tmp = out.with_suffix(".tmp.png")
        r = run_cmd([find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", src,
                     "-frames:v", "1", "-vf", ",".join(vf), str(tmp)])
        if r.returncode == 0 and tmp.exists():
            os.replace(tmp, out)
            return str(out)
    except Exception:
        pass
    return None


def make_strip(src: str, frames: int = 24, height: int = 56) -> str | None:
    """Смуга кадрів для доріжки відео на таймлайні: `frames` кадрів рівномірно, склеєні в один PNG.
    Один запуск ffmpeg; кеш як у мініатюр."""
    try:
        # v2: tpad — смуга на всю довжину навіть коли ключових кадрів мало (раніше обривалась на останньому ключовому)
        out = thumb_path(src, f"strip2|{frames}|{height}")
        if out.exists() and out.stat().st_size > 100:
            return str(out)
        info = probe(src)
        if not info.duration:
            return None
        rate = frames / max(0.5, info.duration)
        tmp = out.with_suffix(".tmp.png")
        r = run_cmd([find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-skip_frame", "nokey", "-i", src, "-an",
                     "-vf", f"tpad=stop_mode=clone:stop_duration={info.duration:.3f},fps={rate:.5f},"
                     f"scale=-2:{height}:flags=fast_bilinear,tile={frames}x1",
                     "-frames:v", "1", "-fps_mode", "vfr", str(tmp)])
        if r.returncode != 0 or not tmp.exists():
            # запасний варіант без skip_frame (деякі кодеки)
            r = run_cmd([find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", src, "-an",
                         "-vf", f"tpad=stop_mode=clone:stop_duration={info.duration:.3f},fps={rate:.5f},"
                     f"scale=-2:{height}:flags=fast_bilinear,tile={frames}x1",
                         "-frames:v", "1", str(tmp)])
        if r.returncode == 0 and tmp.exists():
            os.replace(tmp, out)
            return str(out)
    except Exception:
        pass
    return None
