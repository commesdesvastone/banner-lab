"""Інспектор праворуч відкривається ЛИШЕ вибором на таймлайні: клік, перетягування й масштаб плашки в прев'ю
його не відкривають (у пачці плашку підлаштовують на кожному відео). Відкритий — лишається і йде за вибором;
зняття вибору і перехід до наступного відео пачки його закривають.
Запуск: python tests/test_inspector_timeline_only.py"""
import os
import subprocess
import sys
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_insp_tl_")


def _fail(*exc):           # помилка → одразу код 1 (інакше Qt-вікно не дає процесу завершитись і CI висить)
    import traceback
    traceback.print_exception(*exc); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)


sys.excepthook = _fail

from core.probe import find_tool

FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_insp_tl_media_")


def mk(name: str, dur: float) -> str:
    p = os.path.join(TMP, name)
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=180x320:d={dur}:r=25", "-f", "lavfi",
                    "-i", f"sine=d={dur}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", p], check=True)
    return p


A, B = mk("a.mp4", 40), mk("b.mp4", 34)
BAN = os.path.join(TMP, "ban.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x90:d=4", BAN], check=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
app = QApplication([])
from ui.main_window import MainWindow


def wait(n=8):
    for _ in range(n):
        app.processEvents(); QTest.qWait(10)


w = MainWindow(); w.resize(1400, 900); w.show(); wait()
w._settings["auto_banner"] = False
w.add_profiles_from_paths([BAN]); wait()
p = w.cur_profile()
p.auto_smart_pause, p.auto_gap_min, p.auto_gap_max, p.default_duration, p.auto_start = False, 2.0, 2.0, 3.0, 2.0
w.set_video_queue([A, B]); wait()
w.fill_profile_full(p); wait()
pls = sorted(w.project.placements, key=lambda x: x.start)
assert len(pls) >= 2
bus = w.editor_bus
assert not w.right_card.isVisible()

# 1. Прев'ю: вибір, перетягування, масштаб — панель не виїжджає, вибір є
bus.selectRequested.emit(pls[0].id); wait()
assert w.selected_id == pls[0].id and not w.right_card.isVisible(), "клік у прев'ю не відкриває інспектор"
bus.undoSnapshotRequested.emit()
bus.itemMoved.emit(pls[0].id, 0.4, 0.45); bus.itemScaled.emit(pls[0].id, 0.5); bus.itemMoveFinished.emit(pls[0].id); wait()
assert not w.right_card.isVisible(), "перетягування / масштаб у прев'ю не відкривають інспектор"
print("[OK] Preview select / drag / scale keeps inspector hidden")

# 2. Таймлайн: вибір відкриває; далі вибір у прев'ю — панель лишається і йде за вибором
w.timeline.selectionChanged.emit(pls[0].id); wait(30)
assert w.right_card.isVisible(), "вибір на таймлайні відкриває інспектор"
bus.selectRequested.emit(pls[1].id); wait()
assert w.right_card.isVisible() and w.selected_id == pls[1].id
print("[OK] Timeline selection opens inspector; it stays open and follows preview selection")

# 3. Зняття вибору закриває; наступний вибір у прев'ю знову не відкриває
w.timeline.selectionChanged.emit(None); wait()
assert not w.right_card.isVisible()
bus.selectRequested.emit(pls[0].id); wait()
assert not w.right_card.isVisible()
w.timeline.multiSelectRequested.emit([pls[0].id, pls[1].id], pls[0].id); wait(30)
assert w.right_card.isVisible(), "мультивибір на таймлайні теж відкриває"
print("[OK] Deselect closes; timeline multiselect opens")

# 4. Наступне відео пачки: панель закривається, вибір у прев'ю там її не відкриває
w.step_queue(1); wait(40)
assert not w.right_card.isVisible(), "перехід до наступного відео не відкриває інспектор"
q = sorted(w.project.placements, key=lambda x: x.start)
if q:
    bus.selectRequested.emit(q[0].id); wait()
    assert not w.right_card.isVisible()
print("[OK] Next batch video: inspector stays hidden")
sys.stdout.flush()
os._exit(0)                # без зависання на закритті Qt Multimedia (CI)
