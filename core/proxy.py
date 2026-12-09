"""Легкі проксі-копії для плавного прев'ю (експорт завжди з оригіналів)."""
import hashlib
import os
from pathlib import Path
from .store import app_dir
from . import fsutil
from .probe import find_tool, run_cmd

MAIN_LONG, BANNER_W = 720, 320   # довша сторона main-проксі (підходить і для 9:16)
HEAVY_LONG = 1920                # вище 1080p (довша сторона) — прев'ю з легкої копії
HEAVY_BITRATE = 12_000_000       # або бітрейт вище 12 Мбіт/с (телефонні 4K/60, ProRes тощо)


def needs_proxy(src: str, width: int, height: int, duration: float) -> bool:
    """Чи варто робити легку копію для прев'ю: вище 1080p або високий бітрейт."""
    if max(width, height) > HEAVY_LONG:
        return True
    try:
        return duration > 0 and os.path.getsize(src) * 8 / duration > HEAVY_BITRATE
    except OSError:
        return False


def proxy_dir() -> Path:
    d = app_dir() / "proxies"; d.mkdir(exist_ok=True); return d


def proxy_path(src: str, kind: str) -> Path:
    st = os.stat(src)
    key = hashlib.sha1(f"{os.path.abspath(src)}|{st.st_size}|{int(st.st_mtime)}|{kind}|v3".encode()).hexdigest()[:16]
    return proxy_dir() / f"{kind}_{key}.mp4"


def existing(src: str, kind: str):
    try:
        p = proxy_path(src, kind)
        return str(p) if p.exists() and p.stat().st_size > 1000 else None
    except OSError:
        return None


def make_proxy(src: str, kind: str, has_audio: bool = True) -> str:
    dst = proxy_path(src, kind); tmp = fsutil.tmp_for(dst)
    if kind == "main":
        vf = f"scale='if(gt(iw,ih),min({MAIN_LONG},iw),-2)':'if(gt(iw,ih),-2,min({MAIN_LONG},ih))'"
    else:
        vf = f"scale='min({BANNER_W},iw)':-2,fps=30"
    base = [find_tool("ffmpeg"), "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", src,
            "-vf", vf, "-g", "8", "-keyint_min", "8", "-pix_fmt", "yuv420p"]
    aud = ["-c:a", "aac", "-b:a", "128k"] if has_audio else ["-an"]
    attempts = []
    if kind == "main":
        attempts.append(base + ["-c:v", "h264_nvenc", "-preset", "p2", "-cq", "30", "-b:v", "0"] + aud)
    attempts.append(base + ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"] + aud)
    err = ""
    for a in attempts:
        r = run_cmd(a + ["-movflags", "+faststart", str(tmp)])
        if r.returncode == 0 and tmp.exists() and fsutil.replace(tmp, dst):
            return str(dst)
        err = r.stderr
        try: tmp.unlink()
        except OSError: pass
    raise RuntimeError(err[-300:] or "не вдалося створити проксі")
