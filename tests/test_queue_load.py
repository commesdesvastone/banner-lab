"""Багато відео в черзі одразу (звіт 1.6.3: «закинув 5+ відео — завис»).
Перевіряє: обмежений пул (не більше 2 ffmpeg одночасно), швидке повернення set_video_queue,
стан «завантаження…» в рядку і його зникнення, сторож інтерфейсу. Запуск: python tests/test_queue_load.py"""
import os
import subprocess
import sys
import tempfile
import threading
import time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_queue_")

from core import bgpool, thumbs
from core.probe import find_tool
from core.watchdog import Watchdog

# --- core: пул обмежує паралельність і переживає збій задачі
pool = bgpool.BgPool(workers=2)
lock, cur, peak, done = threading.Lock(), [0], [0], []


def job(i):
    with lock:
        cur[0] += 1; peak[0] = max(peak[0], cur[0])
    time.sleep(0.03)
    with lock:
        cur[0] -= 1; done.append(i)


pool.submit(lambda: 1 / 0)
for i in range(12):
    pool.submit(lambda i=i: job(i))
t_end = time.time() + 10
while len(done) < 12 and time.time() < t_end:
    time.sleep(0.01)
assert len(done) == 12 and peak[0] <= 2, (len(done), peak[0])

order: list[str] = []
p1 = bgpool.BgPool(workers=1)
gate = threading.Event()
p1.submit(gate.wait)                       # зайняти єдиного робітника
p1.submit(lambda: order.append("n"))
p1.submit(lambda: order.append("u"), bgpool.URGENT)
gate.set()
t_end = time.time() + 5
while len(order) < 2 and time.time() < t_end:
    time.sleep(0.01)
assert order == ["u", "n"], order
print("[OK] bgpool: <=2 concurrent, urgent first, failing task doesn't kill worker")

# --- сторож: зависання записується один раз, відновлення скидає стан
wd = Watchdog(threshold_s=0.05)
time.sleep(0.08)
assert wd.check() and not wd.check() and wd.stalls == 1
wd.beat(); assert not wd.check()
print("[OK] watchdog: logs a stall once with the GUI-thread stack")

# --- справжнє вікно: 8 відео одразу
TMP = tempfile.mkdtemp(prefix="bl_qmedia_")
FF = find_tool("ffmpeg")
files = []
for i in range(8):
    f = os.path.join(TMP, f"v{i}.mp4")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=270x480:d=3:r=25", "-c:v", "libx264",
                    "-preset", "ultrafast", f], check=True)
    files.append(f)

real_run = thumbs.run_cmd
ff_cur, ff_peak = [0], [0]


def counting_run(*a, **k):
    with lock:
        ff_cur[0] += 1; ff_peak[0] = max(ff_peak[0], ff_cur[0])
    try:
        time.sleep(0.05)
        return real_run(*a, **k)
    finally:
        with lock:
            ff_cur[0] -= 1


thumbs.run_cmd = counting_run

from PySide6.QtWidgets import QApplication
app = QApplication([])
import ui.dialogs as D
D.show_notice = lambda *a, **k: print("NOTICE", a[1:3])
from ui.main_window import MainWindow
w = MainWindow(); w.resize(1400, 900); w.show(); app.processEvents()
w._settings["auto_banner"] = False      # автоплашка — tests/test_auto_banner.py

t0 = time.perf_counter()
w.set_video_queue(files)
dt = time.perf_counter() - t0
assert dt < 2.0, f"set_video_queue заблокував інтерфейс на {dt:.2f} с"
texts = [w.queue_list.item(i).text() for i in range(w.queue_list.count())]
assert len(texts) == 8 and any("завантаження" in t for t in texts), texts

t_end = time.time() + 60
while time.time() < t_end:
    app.processEvents(); time.sleep(0.01)
    if all(("vid", f) in w._thumbs for f in files) and ("strip", files[0]) in w._thumbs:
        break
app.processEvents()
assert all(w._thumbs.get(("vid", f)) for f in files), "не всі мініатюри готові"
texts = [w.queue_list.item(i).text() for i in range(w.queue_list.count())]
assert not any("завантаження" in t for t in texts), texts
assert ff_peak[0] <= bgpool.MAX_WORKERS, f"одночасно ffmpeg: {ff_peak[0]}"
print(f"[OK] queue of 8 videos: returns in {dt:.2f}s, thumbs loaded, peak ffmpeg {ff_peak[0]}")
