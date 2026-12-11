"""Кадри плашки для прев'ю, вже очищені від фону ТИМ САМИМ фільтром FFmpeg, що й експорт.

Прев'ю більше не рахує хромакей у Python на кожному кадрі: кліп (3–10 с) один раз проганяється
через FFmpeg у фоні, кадри лежать у пам'яті як RGBA. Результат = експорт (та сама формула),
а відтворення — просто вибір готового кадру.
"""
from __future__ import annotations
import hashlib
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import numpy as np
from .chroma import ffmpeg_key_chain, banner_height, banner_key_chain, scaled_crop
from .probe import find_tool, probe, _NOWIN
from .bbox import content_bbox
from .applog import get_logger
from . import fsutil

_log = get_logger(__name__)

PREVIEW_FULL_W = 360      # ширина ПОВНОЇ плашки в кадрах прев'ю (px)
MAX_FRAMES = 450          # стеля пам'яті
MAX_FPS = 30.0
MAX_SPAN = 30.0           # секунд від початку файлу; довша плашка — нижча частота кадрів; далі — окремі кадри FFmpeg
DISK_CACHE_BYTES = 2 * 1024 ** 3   # стеля дискового кешу готових кадрів (LRU за часом використання)
_DISK_VERSION = "k3"       # змінити, якщо змінюється формат кадрів або ланцюжок фільтрів


@dataclass
class KeyedClip:
    frames: np.ndarray        # (N, h, w, 4) uint8 RGBA — лише видима (обрізана) частина
    fps: float
    full_w: int               # розмір повної плашки в пікселях кадрів прев'ю
    full_h: int
    off_x: int                # де обрізаний шматок лежить у повній плашці
    off_y: int

    @property
    def duration(self) -> float:
        return len(self.frames) / self.fps if self.fps else 0.0

    def index_at(self, t: float) -> int:
        n = len(self.frames)
        return int(t * self.fps) % n if n else 0

    def nbytes(self) -> int:
        return int(self.frames.nbytes)


def clip_key(path: str, key_on: bool, color: str, inten: int, shadows: int, key_w: int = 0) -> tuple:
    """key_w — ширина плашки в пікселях ЕКСПОРТУ (на ній рахується ключ); 0 — PREVIEW_FULL_W."""
    try:
        st = os.stat(path)
        return (os.path.abspath(path), int(st.st_mtime), st.st_size, bool(key_on), color.upper(), int(inten), int(shadows),
                int(key_w))
    except OSError:
        return (path, 0, 0, bool(key_on), color.upper(), int(inten), int(shadows), int(key_w))


# --- дисковий кеш: кадри зберігаються як .npy і відкриваються через mmap (миттєво, без FFmpeg) ---

def _disk_dir() -> Path:
    from .store import app_dir
    d = app_dir() / "keycache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _disk_name(key: tuple) -> str:
    sig = (_DISK_VERSION, PREVIEW_FULL_W, MAX_FRAMES, MAX_FPS, MAX_SPAN,
           ffmpeg_key_chain(key[4], key[5], key[6]) if key[3] else "nokey") + tuple(key)
    return hashlib.sha1(repr(sig).encode("utf-8")).hexdigest()[:20]


def load_cached(key: tuple, directory: Path | None = None) -> KeyedClip | None:
    """Готовий кліп із диска або None. Кадри не читаються в пам'ять одразу (mmap, copy-on-write)."""
    if not key or not key[1]:          # файл недоступний (mtime=0) — не кешуємо
        return None
    d = directory or _disk_dir()
    name = _disk_name(key)
    meta_p, data_p = d / f"{name}.json", d / f"{name}.npy"
    try:
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        import numpy as np
        frames = np.load(data_p, mmap_mode="c")
        if frames.ndim != 4 or frames.shape[3] != 4 or len(frames) != meta["n"]:
            raise ValueError("пошкоджений кеш")
        now = time.time()
        os.utime(meta_p, (now, now))
        return KeyedClip(frames, float(meta["fps"]), int(meta["full_w"]), int(meta["full_h"]),
                         int(meta["off_x"]), int(meta["off_y"]))
    except FileNotFoundError:
        return None
    except Exception:
        _log.warning("Кеш кадрів %s пошкоджено, буде перебудовано", name, exc_info=True)
        for f in (meta_p, data_p):
            try:
                f.unlink()
            except OSError:
                pass
        return None


def save_cached(key: tuple, clip: KeyedClip, directory: Path | None = None,
                limit: int = DISK_CACHE_BYTES) -> None:
    """Записати кліп на диск (атомарно) і прибрати найдавніші записи понад `limit`."""
    if not key or not key[1]:
        return
    d = directory or _disk_dir()
    name = _disk_name(key)
    try:
        tmp = fsutil.tmp_for(d / f"{name}.npy")
        import numpy as np
        np.save(tmp, np.ascontiguousarray(clip.frames), allow_pickle=False)
        if not fsutil.replace(tmp, d / f"{name}.npy"):
            return
        meta = {"n": len(clip.frames), "fps": clip.fps, "full_w": clip.full_w, "full_h": clip.full_h,
                "off_x": clip.off_x, "off_y": clip.off_y, "src": os.path.basename(str(key[0]))}
        fsutil.write_text(d / f"{name}.json", json.dumps(meta))
    except OSError:
        _log.warning("Не вдалося записати кеш кадрів", exc_info=True)
        return
    _evict(d, limit, keep=name)


def disk_cache_size(directory: Path | None = None) -> int:
    """Скільки байтів займає дисковий кеш кадрів прев'ю (Налаштування → Сховище)."""
    d = directory or _disk_dir()
    total = 0
    for f in d.iterdir() if d.exists() else ():
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            continue
    return total


def clear_disk_cache(directory: Path | None = None) -> tuple[int, int]:
    """Видалити файли дискового кешу кадрів. Повертає (звільнено байтів, скільки файлів кадрів пропущено).
    Файли, відкриті зараз прев'ю (mmap), Windows не дає видалити — їх пропускаємо, кеш перебудується сам."""
    d = directory or _disk_dir()
    freed = skipped = 0
    files = [f for f in d.iterdir() if f.is_file()] if d.exists() else []
    # спершу кадри (.npy), потім описи (.json) — опис зайнятого кліпу лишаємо, щоб _evict його бачив
    for f in sorted(files, key=lambda f: f.suffix == ".json"):
        if f.suffix == ".json" and f.with_suffix(".npy").exists():
            continue
        try:
            size = f.stat().st_size
            f.unlink()
            freed += size
        except OSError:
            skipped += 1
    _log.info("Кеш прев'ю очищено: %.1f МБ, пропущено файлів: %d", freed / 1e6, skipped)
    return freed, skipped


def _evict(d: Path, limit: int, keep: str = "") -> None:
    entries = []
    for m in d.glob("*.json"):
        data = m.with_suffix(".npy")
        try:
            entries.append((m.stat().st_mtime, m, data, data.stat().st_size if data.exists() else 0))
        except OSError:
            continue
    total = sum(e[3] for e in entries)
    for _, m, data, size in sorted(entries, key=lambda e: e[0]):
        if total <= limit:
            break
        if m.stem == keep:
            continue
        try:
            data.unlink()          # на Windows відкритий через mmap файл не видалиться — пропускаємо
            m.unlink()
            total -= size
        except OSError:
            continue


def get_keyed_clip(path: str, key_on: bool, color: str, inten: int, shadows: int, key_w: int = 0,
                   cancel: Callable[[], bool] | None = None) -> KeyedClip | None:
    """Кліп із дискового кешу, а якщо його немає — зібрати FFmpeg і зберегти. Блокуюча (фоновий потік)."""
    key = clip_key(path, key_on, color, inten, shadows, key_w)
    clip = load_cached(key)
    if clip is not None:
        return clip
    clip = build_keyed_clip(path, key_on, color, inten, shadows, key_w=key_w, cancel=cancel)
    if clip is not None:
        save_cached(key, clip)
    return clip


def _display_size(n: int, k: float) -> int:
    return max(2, int(round(n * k / 2.0)) * 2)


def build_keyed_clip(path: str, key_on: bool, color: str, inten: int, shadows: int, key_w: int = 0,
                     cancel: Callable[[], bool] | None = None) -> KeyedClip | None:
    """Блокуюча функція (запускати у фоновому потоці). None — якщо не вдалося.

    Ключ рахується ТИМ САМИМ ланцюжком, що в експорті (`chroma.banner_key_chain`), на ширині плашки в експорті
    `key_w`; лише ПІСЛЯ ключа кадр зменшується до ширини прев'ю (з премультиплікацією, щоб зелений
    з прозорих пікселів не затікав на край). Кадри — RGBA з премультиплікованою альфою."""
    import numpy as np
    try:
        info = probe(path)
    except Exception:
        return None
    if not info.width or not info.height:
        return None
    bw = int(key_w) if key_w and key_w >= 2 else PREVIEW_FULL_W
    bh = banner_height(bw, info.width, info.height)
    span = min(info.duration or MAX_SPAN, MAX_SPAN)
    fps = min(MAX_FPS, info.fps or MAX_FPS, MAX_FRAMES / max(span, 0.1))   # довга плашка влазить цілою
    span = min(span, MAX_FRAMES / fps)

    bb = content_bbox(path, info.width, info.height, key_on, color, inten, shadows, span=span)
    rect = scaled_crop(bb, info.width, bw, bh)
    chain = banner_key_chain(f"{fps:.4f}", bw, bh, rect, key_on, color, inten, shadows)
    ox, oy, cw, ch = rect if rect else (0, 0, bw, bh)
    fw, fh = bw, bh
    chain += ["format=gbrap", "premultiply=inplace=1"]
    if bw > PREVIEW_FULL_W:                    # зменшення для пам'яті — вже після ключа
        k = PREVIEW_FULL_W / bw
        fw, fh = PREVIEW_FULL_W, _display_size(bh, k)
        ox, oy = int(round(ox * k)), int(round(oy * k))
        cw, ch = max(2, min(fw - ox, _display_size(cw, k))), max(2, min(fh - oy, _display_size(ch, k)))
        chain.append(f"scale={cw}:{ch}:flags=area")
    chain.append("format=rgba")

    args = [find_tool("ffmpeg"), "-v", "error", "-nostdin", "-t", f"{span:.3f}", "-i", path, "-an",
            "-vf", ",".join(chain), "-frames:v", str(MAX_FRAMES), "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
    fb = cw * ch * 4
    try:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, **_NOWIN)
        chunks = []
        while True:
            if cancel is not None and cancel():
                proc.kill(); return None
            buf = proc.stdout.read(fb * 16) if proc.stdout else b""
            if not buf:
                break
            chunks.append(buf)
        proc.wait()
    except Exception:
        _log.warning("Кадри прев'ю не зібрано: %s", os.path.basename(path), exc_info=True)
        return None
    raw = b"".join(chunks)
    n = len(raw) // fb
    if n == 0:
        return None
    frames = np.frombuffer(raw[: n * fb], np.uint8).reshape(n, ch, cw, 4)
    return KeyedClip(frames, fps, fw, fh, ox, oy)


def key_still(path: str, t: float, key_on: bool, color: str, inten: int, shadows: int, key_w: int,
              ) -> np.ndarray | None:
    """Один кадр плашки в 100% розміру експорту (RGBA, звичайна альфа) — для «Перевірки ключа».
    `t` — секунда у файлі. Той самий ланцюжок, що в експорті, без обрізки полів. Блокуюча."""
    import numpy as np
    try:
        info = probe(path)
    except Exception:
        return None
    if not info.width or not info.height or key_w < 2:
        return None
    bw = int(key_w); bh = banner_height(bw, info.width, info.height)
    fps = min(120.0, info.fps or 30.0)
    chain = banner_key_chain(f"{fps:.4f}", bw, bh, None, key_on, color, inten, shadows) + ["format=rgba"]
    args = [find_tool("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-an",
            "-vf", ",".join(chain), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
    try:
        raw = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, **_NOWIN).stdout
    except Exception:
        _log.warning("Кадр перевірки ключа не зібрано: %s", os.path.basename(path), exc_info=True)
        return None
    if len(raw) < bw * bh * 4:
        return None
    return np.frombuffer(raw[: bw * bh * 4], np.uint8).reshape(bh, bw, 4).copy()
