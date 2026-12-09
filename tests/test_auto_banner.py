"""Автоплашка (остання використана плашка сама стає на нові відео, один Ctrl+Z) і експорт в один клік
(без діалогу, в останню папку, прогрес у кнопці). Запуск: python tests/test_auto_banner.py"""
import os
import subprocess
import sys
import tempfile
import time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_auto_")

from core.probe import find_tool

FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_auto_media_")


def mk(name: str, dur: float) -> str:
    p = os.path.join(TMP, name)
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=180x320:d={dur}:r=25",
                    "-f", "lavfi", "-i", f"sine=d={dur}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                    p], check=True)
    return p


A, B, C = mk("a.mp4", 30.0), mk("b.mp4", 40.0), mk("c.mp4", 35.0)
BAN = os.path.join(TMP, "ban.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x90:d=4", BAN], check=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
app = QApplication([])
from ui.main_window import MainWindow


def wait(n=10):
    for _ in range(n):
        app.processEvents(); QTest.qWait(10)


def wait_until(cond, timeout=60.0):
    t_end = time.time() + timeout
    while time.time() < t_end and not cond():
        app.processEvents(); QTest.qWait(20)
    assert cond(), "не дочекались"


w = MainWindow(); w.show(); wait()
w.add_profiles_from_paths([BAN]); wait()
p = w.cur_profile()
p.auto_smart_pause, p.auto_gap_min, p.auto_gap_max, p.default_duration = False, 7.0, 7.0, 4.0


def pls_of(path):
    return w.placements_of(path)


# без «останньої плашки» нічого не ставиться
w.open_single_video(A); wait()
assert w.project.placements == [] and not w._auto_banner_busy
assert w.add_placement_at(p.id); wait()
assert w._ui_state.get("last_applied_profile_id") == p.id

# нова пачка: остання плашка на кожному відео, одним кроком Ctrl+Z
msgs = []
w.statusBar().messageChanged.connect(msgs.append)
w.set_video_queue([A, B, C]); wait()
wait_until(lambda: not w._auto_banner_busy)
assert all(pls_of(v) for v in (A, B, C)), {v: len(pls_of(v)) for v in (A, B, C)}
assert any("додано на 3 відео" in m for m in msgs), msgs
assert all(x.profile_id == p.id for v in (A, B, C) for x in pls_of(v))
w.undo(); wait()
assert all(not pls_of(v) for v in (A, B, C)), "один Ctrl+Z прибирає автоплашку з усіх відео"
w.redo(); wait()
assert all(pls_of(v) for v in (A, B, C))
print("[OK] auto banner: last used profile on every new video, one undo step")

# «+» у черзі: лише нові відео; вже розставлене не чіпається
n_a = len(pls_of(A))
w.set_video_queue([A, B]); wait(); wait_until(lambda: not w._auto_banner_busy)
w.project.placements = w.project.placements[:1]
w._queue_placements[B] = []; w._queue_cleared.add(B)      # очищене користувачем — лишається порожнім
import ui.mw_queue as mq
_orig = mq.QFileDialog.getOpenFileNames
mq.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([C], ""))
w.add_videos_to_queue(); wait(); wait_until(lambda: not w._auto_banner_busy)
mq.QFileDialog.getOpenFileNames = _orig
assert len(w.project.placements) == 1 and pls_of(B) == [] and pls_of(C), (len(w.project.placements), n_a)
print("[OK] auto banner: only new, still empty videos; cleared ones stay empty")

# вимкнено в налаштуваннях — нічого не ставиться
w._settings["auto_banner"] = False
w.set_video_queue([A, B]); wait(30)
assert not w._auto_banner_busy and all(not pls_of(v) for v in (A, B))
w._settings["auto_banner"] = True
print("[OK] auto banner: off in Settings -> no placements")

# експорт в один клік: остання папка, без діалогу, прогрес у кнопці, «Готово: N відео»
out = tempfile.mkdtemp(prefix="bl_auto_out_")
w._ui_state["export_folder"] = out
w._ui_state["export_template"] = "{video}"
w.set_video_queue([A, B, C]); wait(); wait_until(lambda: not w._auto_banner_busy)
seen = []
w._quick_export.progress.connect(lambda t, f: seen.append(t))
w.export_quick(); wait()
assert w._quick_export.running() and w.btn_export.is_busy()
wait_until(lambda: not w._quick_export.running(), 180); wait(20)
files = sorted(f for f in os.listdir(out) if f.endswith(".mp4"))
assert len(files) == 3, files
assert any(t.startswith("Експорт ") and "/3" in t for t in seen), seen[:5]
assert not w.btn_export.is_busy() and "3 відео" in w.lbl_head.text()
assert w.statusBar().currentMessage().startswith("Готово: 3 відео"), w.statusBar().currentMessage()
assert w.btn_open_out.isVisibleTo(w)
print("[OK] one-click export: 3 videos to the last folder, progress in the button")

# немає папки — питає один раз
w._ui_state["export_folder"] = ""
import ui.mw_actions as ma
asked = []
_o = ma.QFileDialog.getExistingDirectory
ma.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: (asked.append(1), "")[1])
w.export_quick(); wait()
ma.QFileDialog.getExistingDirectory = _o
assert asked == [1] and not w._quick_export.running()
print("[OK] one-click export asks for the folder when none was chosen")
w.dirty = False
w.close()
