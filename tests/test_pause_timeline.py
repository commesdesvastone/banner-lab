"""Таймлайн у часі готового ролика (Pause розрізає відео), відтворення з середини плашки, кліки по плашці в прев'ю.
Запуск: python tests/test_pause_timeline.py"""
import sys
import os
import subprocess
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_pausetl_")


def _fail(*exc):           # помилка → одразу код 1 (інакше Qt-вікно не дає процесу завершитись і CI висить)
    import traceback
    traceback.print_exception(*exc); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)


sys.excepthook = _fail

# --- 1. чиста математика (core/timing.py) ---
from core.timing import output_duration, output_segments, output_time, pause_windows, source_at

sp = [(10.0, 6.0)]
assert abs(output_duration(28.9, sp) - 34.9) < 1e-9
segs = output_segments(28.9, sp)
assert [(s.kind, round(s.out_a, 3), round(s.out_b, 3), s.src_a) for s in segs] == \
    [("video", 0.0, 10.0, 0.0), ("frozen", 10.0, 16.0, 10.0), ("video", 16.0, 34.9, 10.0)], segs
assert source_at(13.0, sp) == (10.0, 0, 3.0)
assert source_at(20.0, sp) == (14.0, None, 0.0)
assert source_at(5.0, sp) == (5.0, None, 0.0)
sp2 = [(20.0, 2.0), (5.0, 3.0)]                       # порядок у списку не важливий
assert pause_windows(sp2) == [(23.0, 25.0), (5.0, 8.0)]
for t in (0.0, 4.9, 6.0, 19.0, 21.0, 29.0):            # поза паузами — обернена до output_time
    src, idx, _ = source_at(output_time(t, sp2), sp2)
    assert idx is None and abs(src - t) < 1e-9, (t, src)
assert source_at(24.5, sp2) == (20.0, 0, 1.5)
print("[OK] output-time mapping: segments, frozen frames, total length, inverse")

# --- 2. справжнє вікно ---
from core.probe import find_tool
FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_pausetl_media_")
MAIN, BAN = os.path.join(TMP, "main.mp4"), os.path.join(TMP, "ban.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:d=10:r=25", "-f", "lavfi", "-i", "sine=d=10",
                "-shortest", MAIN], check=True)
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=320x180:d=4", BAN], check=True)
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from tests.qtwait import qwait
app = QApplication([])
import ui.dialogs as D
D.show_notice = lambda *a, **k: print("NOTICE", a[1:3])
from ui.main_window import MainWindow
from core.models import Placement, PAUSE, OVERLAY
from core.timing import set_tail_guard
set_tail_guard(0.0)                                    # 10-секундне відео: без захисного хвоста
w = MainWindow(); w.resize(1400, 900); w.show(); app.processEvents()
w._settings["auto_banner"] = False
w.load_video(MAIN); app.processEvents()
w.add_profiles_from_paths([BAN]); app.processEvents()
prof = w.cur_profile()
pz = Placement(profile_id=prof.id, start=2.0, duration=3.0, mode=PAUSE)
ov = Placement(profile_id=prof.id, start=6.0, duration=2.0, mode=OVERLAY)
w.project.placements[:] = [pz, ov]; w.selected_id = None; w.refresh_all()


def wait(n=10):
    for _ in range(n):
        app.processEvents(); qwait(15)


wait(20)
tl = w.timeline; tl.refresh()
assert abs(tl.duration - 13.0) < 0.05, tl.duration                    # 10 с відео + 3 с паузи
assert abs(w.out_duration() - 13.0) < 0.05 and "00:13.00" in w.lbl_total.text(), w.lbl_total.text()
kinds = [(s.kind, round(s.out_a, 2), round(s.out_b, 2)) for s in tl._omap()["segs"]]
assert kinds == [("video", 0.0, 2.0), ("frozen", 2.0, 5.0), ("video", 5.0, 13.0)], kinds
lanes = {p.id: ln for p, ln in tl.layout_lanes()}
rp, ro = tl.rect_of(pz, lanes[pz.id]), tl.rect_of(ov, lanes[ov.id])
assert abs(rp.left() - tl.x_of(2.0)) < 0.5 and abs(rp.width() - 3.0 * tl.pps) < 0.5, "Pause — над своїм застиглим кадром"
assert abs(ro.left() - tl.x_of(9.0)) < 0.5, "Overlay після паузи зсунутий на її тривалість"
pm = tl.grab(); assert not pm.isNull()
print("[OK] timeline in output time: video split at Pause, frozen segment, overlay shifted, total 13 s")

# --- 3. відтворення з середини Pause ---
w.seek(3.5, throttle=False); wait()
assert w.pause_ctx is pz and not w._pause_running, "плейхед усередині паузи — пауза стоїть на 1.5 с"
assert abs(w._pause_local() - 1.5) < 0.01 and abs(w.cur_time() - 2.0) < 0.01
assert abs(w.cur_out_time() - 3.5) < 0.01 and abs(tl.playhead - 3.5) < 0.01
lay = w.layers[prof.id]
assert abs(lay.last_local - 1.5) < 0.05, ("кадр плашки на 1.5 с", lay.last_local)
w.toggle_play(); wait(3)
assert w._pause_running and w.pause_timer.isActive() and w.pause_timer.remainingTime() <= 1500, w.pause_timer.remainingTime()
assert w.main_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState, "відео стоїть, доки йде плашка"
w.toggle_play(); wait(2)
assert not w._pause_running and w.pause_ctx is pz and w._pause_local() >= 1.5, "пауза під час Pause — стоп на тому ж кадрі"
# ще раз play → плашка доходить до кінця, відео йде далі
w.toggle_play()
for _ in range(300):                                   # до 6 с: CI буває повільним
    if w.pause_ctx is None: break
    wait(2)
assert w.pause_ctx is None and pz.id in w.done_pauses, "після паузи відео продовжується"
w.toggle_play(); wait()
print("[OK] play from the middle of a Pause continues the banner, video stays frozen until it ends")

# --- 4. середина Overlay: плашка з відповідної секунди ---
w.seek(10.0, throttle=False); wait()                    # вихідні 10 с = джерело 7 с; Overlay з 9 с → 1 с
assert w.pause_ctx is None and pz.id in w.done_pauses
assert abs(w.main_player.position() / 1000.0 - 7.0) < 0.05, w.main_player.position()
assert abs(w.layers[prof.id].last_local - 1.0) < 0.05, w.layers[prof.id].last_local
# кінець застиглого кадру = відео одразу після паузи
w.seek(5.0, throttle=False); wait()
assert w.pause_ctx is None and pz.id in w.done_pauses and abs(w.cur_time() - 2.0) < 0.05
print("[OK] seeking inside an Overlay shows the banner at the matching offset")

# --- 5. прев'ю: клік по плашці не перемикає відтворення, по порожньому — перемикає ---
calls = []; w.toggle_play = lambda: calls.append(1)
w.selected_id = ov.id; w._ghost_visible = True; w.toggle_safe_zone(True); w.seek(10.0, throttle=False); wait()
lay = w.layers[prof.id]; it = lay.item
if it.pixmap().isNull():
    pm = QPixmap(160, 90); pm.fill(Qt.GlobalColor.red); it.setPixmap(pm); lay.apply_geometry(force=True)
lay.show(1.0); wait()
c = w.view.mapFromScene(it.mapToScene(it.boundingRect().center()))
cx0 = w.current_item_pos(ov.id)[0]
QTest.mousePress(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, c)
QTest.mouseMove(w.view.viewport(), c + QPoint(40, 10))
QTest.mouseRelease(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, c + QPoint(40, 10)); wait()
assert calls == [], "перетягування плашки не вмикає відтворення"
assert w.current_item_pos(ov.id)[0] != cx0, "плашка зсунулась"
QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, c + QPoint(40, 10)); wait()
assert calls == [], "клік по плашці не вмикає відтворення"
sr = w.view.mapFromScene(w.scene.sceneRect()).boundingRect()
empty = QPoint(sr.left() + 6, sr.bottom() - 6)
assert not w.view.banner_at(empty)
QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, empty); wait()
assert calls == [1], "клік у порожнє місце кадру — play/pause"
print("[OK] preview: dragging/clicking a banner never toggles playback, empty area does")
os._exit(0)
