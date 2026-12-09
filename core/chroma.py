"""Параметри Chroma Key: єдине відображення Intensity/Shadows -> FFmpeg (експорт) і numpy (прев'ю).
Зберігає 100% оригінальних кольорів усередині банера (без глобального despill).
numpy імпортується лише в функціях прев'ю: експорт і старт програми його не чекають (~0,3 с).
"""
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import numpy as np


def hex_to_rgb(h: str) -> tuple[int, ...]:
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def key_params(intensity: int, shadows: int) -> tuple[float, float]:
    """Intensity 0..100 -> similarity, Shadows 0..100 -> blend (м'якість краю / збереження тіней)."""
    sim = 0.02 + 0.38 * max(0, min(100, intensity)) / 100.0
    blend = 0.02 + 0.28 * max(0, min(100, shadows)) / 100.0
    return sim, blend


def ffmpeg_key_chain(color: str, intensity: int, shadows: int) -> str:
    sim, blend = key_params(intensity, shadows)
    return f"chromakey=color=0x{color.lstrip('#').upper()}:similarity={sim:.4f}:blend={blend:.4f}"


def _uv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """RGB(0..255, ..., 3) -> (U, V) за BT.601 limited, як у YUV-кодеках."""
    import numpy as np
    f = rgb.astype(np.float32, copy=False)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    u = -0.1687 * r - 0.3313 * g + 0.5 * b + 128.0
    v = 0.5 * r - 0.4187 * g - 0.0813 * b + 128.0
    return u, v


def key_alpha(rgb: np.ndarray, color: str, intensity: int, shadows: int) -> np.ndarray:
    """Альфа 0..255 (uint8) для кадру HxWx3 — повторює формулу libavfilter chromakey."""
    import numpy as np
    sim, blend = key_params(intensity, shadows)
    ku, kv = _uv(np.array([hex_to_rgb(color)], dtype=np.uint8).reshape(1, 3))
    u, v = _uv(rgb)
    diff = np.sqrt(((u - ku) ** 2 + (v - kv) ** 2) / (2.0 * 255.0 * 255.0))
    a = np.clip((diff - sim) / max(blend, 1e-4), 0.0, 1.0)
    return (a * 255).astype(np.uint8)


def despill_green_edges(rgb: np.ndarray, alpha: np.ndarray, mix: float = 0.5) -> np.ndarray:
    """Прибирає зелений відблиск ТІЛЬКИ на напівпрозорих краях (0 < alpha < 245), не змінюючи кольори всередині банера."""
    import numpy as np
    edge = (alpha > 0) & (alpha < 245)
    if not np.any(edge):
        return rgb
    out = rgb.astype(np.float32)
    lim = (out[..., 0] + out[..., 2]) * 0.5
    excess = np.maximum(out[..., 1] - lim, 0)
    out[..., 1] = np.where(edge, np.minimum(out[..., 1], np.maximum(lim, 0) + excess * (1 - mix)), out[..., 1])
    return np.clip(out, 0, 255).astype(np.uint8)


def apply_key(rgb: np.ndarray, color: str, intensity: int, shadows: int) -> np.ndarray:
    """RGB -> RGBA для прев'ю без спотворення кольорів усередині банера."""
    import numpy as np
    a = key_alpha(rgb, color, intensity, shadows)
    r, g, b = hex_to_rgb(color)
    if g > r + 40 and g > b + 40:
        rgb = despill_green_edges(rgb, a)
    return np.dstack([rgb, a])
