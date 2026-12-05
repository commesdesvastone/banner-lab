"""Автоматичне видалення будь-якого фону плашки за допомогою ШІ (rembg / U2-Net)."""
from __future__ import annotations
import hashlib
import os
import subprocess
import sys
from pathlib import Path
import numpy as np

from .probe import probe, find_tool
from .store import app_dir


def has_rembg() -> bool:
    import importlib.util
    return (
        importlib.util.find_spec("rembg") is not None
        and importlib.util.find_spec("onnxruntime") is not None
        and importlib.util.find_spec("PIL") is not None
    )


def install_rembg():
    import importlib
    if getattr(sys, "frozen", False):
        # У зібраному .exe sys.executable — це сама програма, pip там недоступний.
        raise RuntimeError("У версії .exe ШІ-модуль не встановлюється автоматично. "
                           "Потрібна збірка з уже вбудованими rembg + onnxruntime.")
    py = sys.executable
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.run(
        [py, "-m", "pip", "install", "--upgrade", "rembg[cpu]", "onnxruntime", "pillow"],
        capture_output=True, text=True, creationflags=flags
    )
    importlib.invalidate_caches()
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "")[-600:] or "Не вдалося встановити rembg.")


def _cache_path(video_path: str) -> Path:
    st = os.stat(video_path)
    key = hashlib.sha1(f"{os.path.abspath(video_path)}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    d = app_dir() / "ai_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{Path(video_path).stem}_{key}_rgba.mov"


def remove_bg_ai(video_path: str, progress_cb=None, cancel=None) -> str:
    if not os.path.exists(video_path):
        raise FileNotFoundError(f"Файл плашки не знайдено: {video_path}")
    out = _cache_path(video_path)
    if out.exists() and out.stat().st_size > 1024:
        if progress_cb:
            progress_cb(1.0, "Готово (з кешу)")
        return str(out)

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    from rembg import new_session, remove
    from PIL import Image

    info = probe(video_path)
    w, h = info.width, info.height
    fps = info.fps or 30.0
    total_frames = max(1, int(round(info.duration * fps)))
    ff = find_tool("ffmpeg")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

    if progress_cb:
        progress_cb(0.02, "Завантаження ШІ-моделі…")
    session = new_session("u2netp")

    dec = subprocess.Popen(
        [ff, "-v", "error", "-i", video_path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags
    )
    tmp_out = str(out) + ".tmp.mov"
    enc_cmd = [
        ff, "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", f"{fps:.3f}", "-i", "-",
    ]
    if info.has_audio:
        enc_cmd += ["-i", video_path, "-map", "0:v", "-map", "1:a", "-c:a", "copy"]
    enc_cmd += ["-c:v", "qtrle", "-pix_fmt", "argb", tmp_out]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)

    frame_bytes = w * h * 3
    if dec.stdout is None or enc.stdin is None:
        raise RuntimeError("FFmpeg не відкрив канали даних")
    idx = 0
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("скасовано")
            raw = dec.stdout.read(frame_bytes)
            if not raw or len(raw) < frame_bytes:
                break
            arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3))
            res_img = remove(Image.fromarray(arr), session=session)
            if res_img.mode != "RGBA":
                res_img = res_img.convert("RGBA")
            enc.stdin.write(np.asarray(res_img, dtype=np.uint8).tobytes())
            idx += 1
            if progress_cb and idx % 2 == 0:
                progress_cb(min(0.98, idx / total_frames), f"ШІ прибирає фон: кадр {idx}/{total_frames}")
    finally:
        if dec.stdout: dec.stdout.close()
        if enc.stdin: enc.stdin.close()
        dec.wait()
        enc.wait()

    if enc.returncode != 0:
        err = enc.stderr.read().decode("utf-8", "ignore") if enc.stderr else ""
        if os.path.exists(tmp_out):
            os.remove(tmp_out)
        raise RuntimeError(f"Помилка збереження RGBA: {err[-400:]}")

    os.replace(tmp_out, out)
    if progress_cb:
        progress_cb(1.0, "Готово!")
    return str(out)
