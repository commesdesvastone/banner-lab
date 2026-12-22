"""Межі видимого вмісту плашки після хромакею.

Більшість плашок — невеликий об'єкт на весь зелений кадр. Якщо обрізати прозорі поля
ДО накладання, FFmpeg змішує в рази менше пікселів, а результат піксель-у-піксель той самий.
Межі рахуються по ВСІХ кадрах (низька роздільність), з запасом, і кешуються.
"""
from __future__ import annotations
from .chroma import ffmpeg_key_chain
from .probe import find_tool, _NOWIN

SAMPLE_W = 128          # ширина аналізу (px)
MARGIN = 0.03           # запас з кожного боку (частка розміру кадру)
MIN_GAIN = 0.80         # обрізаємо, лише якщо площа зменшується хоча б на 20%


def _run_raw(args) -> bytes:
    import subprocess
    import time
    from .exporter import note_timing
    t0 = time.perf_counter()
    r = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_NOWIN)
    note_timing(time.perf_counter() - t0, "BBOX " + " ".join(map(str, args))[:200])
    return r.stdout if r.returncode == 0 else b""


class _AnalysisFailed(Exception):
    """FFmpeg не повернув кадрів: такий результат не кешуємо."""


def _bbox(path: str, src_w: int, src_h: int, key_on: bool, color: str, inten: int, shadows: int,
          ts: float, span: float = 0.0) -> tuple[int, int, int, int] | None:
    if src_w <= 0 or src_h <= 0:
        return None
    sh = max(2, int(round(SAMPLE_W * src_h / src_w / 2)) * 2)
    chain = f"scale={SAMPLE_W}:{sh}:flags=area"
    chain += "," + (ffmpeg_key_chain(color, inten, shadows) if key_on else "format=yuva420p")
    chain += ",format=rgba"
    args = [find_tool("ffmpeg"), "-v", "error", "-nostdin"]
    if ts > 0.01:
        args += ["-ss", f"{ts:.3f}"]
    if span > 0:
        args += ["-t", f"{span:.3f}"]          # аналізуємо лише ту частину, що реально потрапить у відео
    args += ["-i", path, "-an", "-vf", chain, "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
    raw = _run_raw(args)
    fb = SAMPLE_W * sh * 4
    n = len(raw) // fb
    if n == 0:
        raise _AnalysisFailed(path)
    import numpy as np                     # лениво: старт програми не чекає numpy
    alpha = np.frombuffer(raw[: n * fb], np.uint8).reshape(n, sh, SAMPLE_W, 4)[..., 3]
    mask = alpha.max(axis=0) > 8            # об'єднання по всіх кадрах
    if not mask.any():
        return None
    ys, xs = np.where(mask)
    x0, x1 = float(xs.min(axis=0)) / SAMPLE_W, float(xs.max(axis=0) + 1) / SAMPLE_W
    y0, y1 = float(ys.min(axis=0)) / sh, float(ys.max(axis=0) + 1) / sh
    x0, y0 = max(0.0, x0 - MARGIN), max(0.0, y0 - MARGIN)
    x1, y1 = min(1.0, x1 + MARGIN), min(1.0, y1 + MARGIN)
    if (x1 - x0) * (y1 - y0) > MIN_GAIN:
        return None
    # у пікселях джерела, вирівняно до парних
    px0 = int(x0 * src_w) // 2 * 2
    py0 = int(y0 * src_h) // 2 * 2
    px1 = min(src_w, -(-int(np.ceil(x1 * src_w)) // 2) * 2)
    py1 = min(src_h, -(-int(np.ceil(y1 * src_h)) // 2) * 2)
    cw, ch = px1 - px0, py1 - py0
    if cw < 4 or ch < 4:
        return None
    return px0, py0, cw, ch


def content_bbox(path: str, src_w: int, src_h: int, key_on: bool, color: str,
                 inten: int, shadows: int, ts: float = 0.0, te: float = 0.0, span: float = 0.0):
    """(x, y, w, h) у пікселях джерела або None (обрізати не варто / не вдалося).
    Кешується на диску (mediacache): плашка аналізується один раз, а не в кожній пачці й після кожного запуску."""
    from .mediacache import cached
    ts, span = round(ts, 2), round(span, 1)
    chain = ffmpeg_key_chain(color, inten, shadows) if key_on else "nokey"
    try:
        v = cached("bbox", path, lambda: _bbox(path, int(src_w), int(src_h), bool(key_on), color, int(inten),
                                               int(shadows), ts, span),
                   f"{src_w}x{src_h}|{chain}|{ts}|{span}|{SAMPLE_W}|{MARGIN}|{MIN_GAIN}")
        return tuple(v) if v else None
    except Exception:
        return None
