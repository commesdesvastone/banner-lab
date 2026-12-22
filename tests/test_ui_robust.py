"""Стійкість і зручність UI: Ctrl+Z, доріжки таймлайна, відкриття проєкту, пошкоджене відео в черзі, повтор експорту.
Запуск: python tests/test_ui_robust.py
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_uirob_")
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsSceneWheelEvent

import ui.export_dialog as ED
import ui.main_window as MW
import ui.mw_playback as PB
import ui.mw_project as MP
from core.batch import is_analyzed
from core.models import OVERLAY, PAUSE, Placement, Project
from core.probe import find_tool

T = tempfile.mkdtemp(prefix="bl_uirob_media_")
sh = lambda *a: subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", *a], check=True)
vids = [os.path.join(T, f"v{i}.mp4") for i in range(3)]
sh("-f", "lavfi", "-i", "testsrc2=s=180x320:r=30:d=40", "-f", "lavfi", "-i", "sine=d=40", "-c:v", "libx264",
   "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", vids[0])
for v in vids[1:]: Path(v).write_bytes(Path(vids[0]).read_bytes())
ban = os.path.join(T, "ban.mp4")
sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=180x320:r=30:d=3", "-vf", "drawbox=x=40:y=100:w=100:h=60:color=red:t=fill",
   "-c:v", "libx264", "-pix_fmt", "yuv420p", ban)

app = QApplication([])


def wait(ms, until=lambda: False):
    """Не QTest.qWait: він тримає GIL, і фонові потоки (імпорт numpy, кадри плашки) майже не рухаються."""
    t_end = time.monotonic() + ms / 1000
    while time.monotonic() < t_end and not until():
        app.processEvents(); time.sleep(0.005)


MW.MainWindow.check_updates_silent = lambda s: None
notices = []
PB.show_notice = MP.show_notice = lambda *a, **k: notices.append(a)
MP.ask_confirm = lambda *a, **k: True
w = MW.MainWindow(); w.show(); app.processEvents()
prof = w.library.add_profile(ban, "B"); w.current_profile_id = prof.id; w.refresh_profiles()
w.open_single_video(vids[0]); wait(200)
a = Placement(prof.id, PAUSE, 5, 3); b = Placement(prof.id, OVERLAY, 20, 3)
w.project.placements = [a, b]; w.refresh_all()

# 1. Клік по плашці без перетягування — жодного кроку Ctrl+Z і цілий Ctrl+Y
tl = w.timeline
def at(pid):
    q, lane = next(x for x in tl.layout_lanes() if x[0].id == pid); return tl.rect_of(q, lane).center().toPoint()
w._redo_stack.append(([], None, None)); u0 = len(w._undo_stack)
QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(a.id))
assert w.selected_id == a.id and len(w._undo_stack) == u0 and len(w._redo_stack) == 1, (len(w._undo_stack), len(w._redo_stack))
print("[OK] клік не засмічує Ctrl+Z")

# 2. Інспектор: серія змін поля — один крок Ctrl+Z, і він справді повертає значення
for v in (2.5, 2.2, 2.0): w.set_placement_attr("duration", v)
assert len(w._undo_stack) == u0 + 1 and w.placement_by_id(a.id).duration == 2.0
w.undo(); assert w.placement_by_id(a.id).duration == 3
w.set_scoped("bg_dim", 40); assert w.placement_by_id(a.id).bg_dim == 40
w.undo(); assert not w.placement_by_id(a.id).bg_dim
print("[OK] Ctrl+Z для інспектора")

# 3. Після зміни режиму й Ctrl+Z таймлайн показує актуальні появи, а не старі об'єкти
w.set_placement_attr("mode", OVERLAY); assert {q.mode for q, _ in tl.layout_lanes()} == {OVERLAY}
w.undo()
assert all(any(q is x for x in w.project.placements) for q, _ in tl.layout_lanes()), "доріжки тримають старі появи"
assert {q.id: q.mode for q, _ in tl.layout_lanes()}[a.id] == PAUSE
print("[OK] доріжки після Ctrl+Z")

# 4. Коліщатко на плашці — один крок на прокручування
w.select_placement(b.id); w.seek(24.0); wait(400)      # час готового ролика: Pause 3 с + 21
it = w.layer_for(w.placement_by_id(b.id)).item
wait(15000, lambda: not it.pixmap().isNull())
assert not it.pixmap().isNull()
u1 = len(w._undo_stack); s0 = w.placement_by_id(b.id).resolved(prof)["scale"]
for _ in range(3):
    e = QGraphicsSceneWheelEvent(QEvent.Type.GraphicsSceneWheel); e.setDelta(120); it.wheelEvent(e)
assert len(w._undo_stack) == u1 + 1 and w.placement_by_id(b.id).resolved(prof)["scale"] > s0
w.undo(); assert abs(w.placement_by_id(b.id).resolved(prof)["scale"] - s0) < 1e-9
print("[OK] Ctrl+Z для коліщатка")

# 5. Видалили плашку, поки її тягнуть — без винятку
QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(b.id))
w.project.placements = [x for x in w.project.placements if x.id != b.id]; tl.refresh()
QTest.mouseMove(tl, QPoint(300, 60)); app.processEvents(); assert tl.drag is None
print("[OK] видалення під час перетягування")
# фонова проксі не стирає повідомлення про дію користувача
w.statusBar().showMessage("Видалено"); w.proxies.status.emit("⚡ Створюю"); w.proxies.status.emit("")
assert w.statusBar().currentMessage() == "Видалено"

# 6. Стрілки — покадрово
w.seek(10.0); wait(100); QTest.keyClick(tl, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
assert abs(w.cur_out_time() - 11.0) < 0.05, w.cur_out_time()
QTest.keyClick(w.view, Qt.Key.Key_Home); assert w.cur_time() < 0.05
print("[OK] стрілки / Home")

# 7. Пошкоджене відео: редактор лишається на попередньому; у пачці відкривається перше справне
bad = os.path.join(T, "bad.mp4"); Path(bad).write_bytes(b"x")
w.set_video_queue([bad, vids[0], vids[1], vids[2]]); assert w.orig_video == vids[0] and w._queue_idx == 1 and notices
w.step_queue(-1); assert w.orig_video == vids[0] and w._queue_idx == 1, w._queue_idx
w.set_video_queue(vids); prof.auto_mode = OVERLAY
assert w.fill_profile_full(prof) > 0 and all(is_analyzed(v, True) for v in vids)
print("[OK] пошкоджене відео в черзі, аналіз пачки")

# 8. Відкриття проєкту: без черги, плашок та історії попередньої роботи
prj = os.path.join(T, "p.bsproj"); Project(vids[1], [Placement(prof.id, OVERLAY, 2, 2)], {prof.id: prof}).save(prj)
w.open_project(prj)
assert (w._video_queue, w._queue_placements, w._undo_stack, w.orig_video, len(w.project.placements)) == ([], {}, [], vids[1], 1)
prj2 = os.path.join(T, "p2.bsproj"); Project(os.path.join(T, "нема.mp4"), [Placement(prof.id, OVERLAY, 2, 2)]).save(prj2)
w.open_project(prj2); assert w.info is None and w.orig_video == "" and len(w.project.placements) == 1
# помилка запису — повідомлення, а не збій; зміни лишаються незбереженими
w.dirty = True; w.project_path = os.path.join(T, "нема_папки", "x.bsproj"); n = len(notices); w.save_project()
assert w.dirty and len(notices) == n + 1
print("[OK] відкриття й збереження проєкту")

# 9. Експорт: після помилки «Повторити невдалі» бере лише невдалі відео
seen = []
def fake_run(jobs, profs, progress, cancel, item_cb=None, **k):
    seen.append([os.path.basename(j[0]) for j in jobs])
    for i in range(len(jobs)): item_cb(i, 1.0, "done: x" if len(seen) > 1 or i != 1 else "error: щось")
    if len(seen) == 1: raise RuntimeError("1 з 3")
ED.run_batch = fake_run; ED.play_done_chime = lambda: None
d = ED.ExportDialog(w, vids, {prof.id: prof}, {v: [Placement(prof.id, OVERLAY, 2, 2)] for v in vids}, [prof], ui_state={})
d.folder = T; d.k_notify.setChecked(False)
d._start(); d.worker.wait(); wait(50)
assert d.b_start.isEnabled() and d.b_start.text() == "Повторити невдалі (1)", d.b_start.text()
d._start(); d.worker.wait(); wait(50)
assert seen == [["v0.mp4", "v1.mp4", "v2.mp4"], ["v1.mp4"]] and not d.b_start.isEnabled(), seen
assert all(r.lbl_state.text().startswith("Готово") for r in d.rows)
print("[OK] повтор невдалих")

# 10. Повільний ffprobe (перший запуск після ввімкнення комп'ютера): вікно живе, поки читається відео
import core.probe as CP
from PySide6.QtCore import QTimer
real_probe, ticks = CP._probe_uncached, []
def slow_probe(path):
    time.sleep(1.0); return real_probe(path)
CP._probe_uncached = slow_probe
tm = QTimer(); tm.timeout.connect(lambda: ticks.append(1)); tm.start(50)
new = os.path.join(T, "slow.mp4"); Path(new).write_bytes(Path(vids[0]).read_bytes())
w.open_single_video(new); tm.stop(); CP._probe_uncached = real_probe
assert w.orig_video == new and len(ticks) >= 8, len(ticks)
print("[OK] повільне читання не блокує вікно")
print("\nALL UI ROBUSTNESS TESTS PASSED")
sys.stdout.flush(); os._exit(0)
