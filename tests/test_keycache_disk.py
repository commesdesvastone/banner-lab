"""Дисковий кеш кадрів прев'ю (core/keycache.py): ті самі кадри, інвалідація, LRU-стеля, пошкоджені файли."""
import os
import sys
import tempfile
import time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_kc_")

from core import keycache as K


def _clip(n=5, seed=0):
    rng = np.random.default_rng(seed)
    return K.KeyedClip(rng.integers(0, 255, (n, 8, 6, 4), dtype=np.uint8), 30.0, 10, 12, 2, 4)


def test_roundtrip_and_invalidation():
    d = Path(tempfile.mkdtemp())
    src = d / "b.mp4"; src.write_bytes(b"x" * 100)
    key = K.clip_key(str(src), True, "#00ff00", 40, 30)
    assert K.load_cached(key, d) is None
    c = _clip()
    K.save_cached(key, c, d)
    got = K.load_cached(key, d)
    assert got is not None and np.array_equal(np.asarray(got.frames), c.frames)
    assert (got.fps, got.full_w, got.full_h, got.off_x, got.off_y) == (30.0, 10, 12, 2, 4)
    got.frames[0, 0, 0, 0] ^= 1                          # copy-on-write: файл не змінюється
    assert np.array_equal(np.asarray(K.load_cached(key, d).frames), c.frames)
    # інші налаштування ключа або змінений файл — інший запис
    assert K.load_cached(K.clip_key(str(src), True, "#00FF00", 41, 30), d) is None
    os.utime(src, (time.time() + 100, time.time() + 100))
    assert K.load_cached(K.clip_key(str(src), True, "#00FF00", 40, 30), d) is None
    # недоступний файл (mtime=0) не кешується
    missing = K.clip_key(str(d / "nope.mp4"), True, "#00FF00", 40, 30)
    K.save_cached(missing, c, d)
    assert K.load_cached(missing, d) is None
    print("[OK] keycache disk: roundtrip, copy-on-write, invalidation by settings/mtime")


def test_corrupt_and_lru():
    d = Path(tempfile.mkdtemp())
    keys = []
    for i in range(4):
        src = d / f"b{i}.mp4"; src.write_bytes(b"x" * (10 + i))
        keys.append(K.clip_key(str(src), False, "#00FF00", 0, 0))
    one = _clip().frames.nbytes + 128
    for i, k in enumerate(keys):
        K.save_cached(k, _clip(seed=i), d, limit=one * 2 + 10)
        time.sleep(0.02)
    alive = [K.load_cached(k, d) is not None for k in keys]
    assert alive[-1] and sum(alive) <= 2, alive                 # найдавніші витіснено
    name = K._disk_name(keys[-1])
    (d / f"{name}.npy").write_bytes(b"broken")
    assert K.load_cached(keys[-1], d) is None                   # пошкоджене → None і видалено
    assert not (d / f"{name}.json").exists()
    print("[OK] keycache disk: LRU limit and corrupt entries are dropped")


if __name__ == "__main__":
    test_roundtrip_and_invalidation()
    test_corrupt_and_lru()
