"""Дисковий кеш ffprobe (шлях + розмір + mtime), рішення про легку копію для прев'ю, авто-паралельність експорту.
Запуск: python tests/test_probe_cache.py"""
import json
import os
import subprocess
import sys
import tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_probe_")

from core import probe as P
from core import batch, proxy

TMP = tempfile.mkdtemp(prefix="bl_probe_media_")
V = os.path.join(TMP, "v.mp4")
subprocess.run([P.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=180x320:d=2:r=25", V],
               check=True)

P._DISK_PATH = os.path.join(TMP, "probecache.json")
a = P.probe(V)
assert os.path.exists(P._DISK_PATH), "запис на диск"
row = next(iter(json.load(open(P._DISK_PATH, encoding="utf-8")).values()))
assert row[1:3] == [180, 320], row

# «перезапуск»: пам'ять порожня, ffprobe недоступний — береться з диска
P._PROBE_CACHE.clear(); P._DISK = None
_orig = P._probe_uncached
P._probe_uncached = lambda path: (_ for _ in ()).throw(AssertionError("повторний ffprobe"))
b = P.probe(V)
assert (b.width, b.height, round(b.duration, 2), b.has_video) == (a.width, a.height, round(a.duration, 2), a.has_video)

# файл змінився (інший mtime) — пробуємо заново
P._PROBE_CACHE.clear(); P._DISK = None
st = os.stat(V); os.utime(V, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
try:
    P.probe(V); raise SystemExit("змінений файл мав пробуватись заново")
except AssertionError:
    pass
P._probe_uncached = _orig
assert P.probe(V).width == 180

# пошкоджений кеш — не падає
open(P._DISK_PATH, "w").write("{oops")
P._PROBE_CACHE.clear(); P._DISK = None
assert P.probe(V).height == 320
print("[OK] probe disk cache: reopen without ffprobe, changed file re-probed, broken file ignored")

# легка копія: вище 1080p або високий бітрейт
assert proxy.needs_proxy(V, 2160, 3840, 10) and not proxy.needs_proxy(V, 1080, 1920, 10)
big = os.path.join(TMP, "big.bin"); open(big, "wb").write(b"\0" * 2_000_000)      # 16 Мбіт за 1 с
assert proxy.needs_proxy(big, 1080, 1920, 1.0) and not proxy.needs_proxy(big, 1080, 1920, 10.0)
print("[OK] proxy only for >1080p or high bitrate")

# паралельність: ручне значення має перевагу, авто — 1..4
batch.set_workers_override(3); assert batch.default_workers() == 3
batch.set_workers_override(0); assert 1 <= batch.default_workers() <= 4
assert batch.nvenc_session_limit() in (3, 5, 8)
print("[OK] export workers: override wins, auto in 1..4")
