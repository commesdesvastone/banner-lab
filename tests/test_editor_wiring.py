"""Справжній Qt (offscreen): прев'ю й таймлайн працюють через EditorContext + сигнали (ui/editor_api.py).
Перевіряє: перетягування плашки в прев'ю (зсув, магніт до центру, напрямні), коліщатко, піпетку,
клік по фону (play/pause), перетягування файлу на прев'ю, перетягування появи на таймлайні, undo-знімки.
Запуск: python tests/test_editor_wiring.py"""
import sys
import os
import subprocess
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_wiring_")
TMP = tempfile.mkdtemp(prefix="bl_media_")
from core.probe import find_tool
FF = find_tool("ffmpeg")
MAIN, BAN = os.path.join(TMP, "main.mp4"), os.path.join(TMP, "ban.mp4")
subprocess.run([FF,"-v","error","-y","-f","lavfi","-i","testsrc=s=540x960:d=10:r=25","-f","lavfi","-i","sine=d=10","-shortest",MAIN],check=True)
subprocess.run([FF,"-v","error","-y","-f","lavfi","-i","color=c=0x00FF00:s=320x180:d=3,drawbox=x=100:y=50:w=80:h=60:c=red:t=fill",BAN],check=True)
from PySide6.QtWidgets import QApplication, QGraphicsSceneMouseEvent
from PySide6.QtCore import QEvent, Qt, QPointF, QPoint, QMimeData, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QDragLeaveEvent, QPixmap
from PySide6.QtTest import QTest
app = QApplication([])
import ui.dialogs as D
D.show_notice = lambda *a, **k: print("NOTICE", a[1:3])
from ui.main_window import MainWindow
import ui.mw_project as mp; mp.show_notice = D.show_notice
w = MainWindow(); w.resize(1400, 900); w.show(); app.processEvents()
w.load_video(MAIN); app.processEvents()
w.add_profiles_from_paths([BAN]); app.processEvents()
from core.models import Placement, OVERLAY
prof = w.cur_profile()
pl = Placement(profile_id=prof.id, start=2.0, duration=2.0, mode=OVERLAY)
w.project.placements.append(pl); w.refresh_all()
w.seek(2.5, throttle=False)
for _ in range(30): app.processEvents(); QTest.qWait(20)
lay = w.layer_for(pl); lay.show()
if lay.item.pixmap().isNull():
    pm = QPixmap(160, 90); pm.fill(Qt.GlobalColor.red); lay.item.setPixmap(pm); lay.apply_geometry(force=True)
it = lay.item
# --- drag banner in preview via scene mouse events
def sev(t, pos, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    e = QGraphicsSceneMouseEvent(t); e.setScenePos(pos); e.setPos(it.mapFromScene(pos)); e.setButton(btn); e.setButtons(btn); e.setModifiers(mods); return e
center = it.mapToScene(it.boundingRect().center())
u0 = len(w._undo_stack); cx0, cy0 = w.current_item_pos(pl.id)
it.mousePressEvent(sev(QEvent.Type.GraphicsSceneMousePress, center))
assert w.selected_id == pl.id, ("select", w.selected_id); assert len(w._undo_stack) == u0 + 1, "undo snapshot"
W, H = w.video_size()
it.mouseMoveEvent(sev(QEvent.Type.GraphicsSceneMouseMove, center + QPointF(W*0.2, H*0.1), mods=Qt.KeyboardModifier.ShiftModifier))
cx1, cy1 = w.current_item_pos(pl.id); print("moved", (cx0, cy0), "->", (cx1, cy1))
assert abs(cx1 - min(1, cx0 + 0.2)) < 0.02 and abs(cy1 - min(1, cy0 + 0.1)) < 0.02
it.mouseReleaseEvent(sev(QEvent.Type.GraphicsSceneMouseRelease, center))
# snap to center
it.mousePressEvent(sev(QEvent.Type.GraphicsSceneMousePress, center))
cx_now, cy_now = w.current_item_pos(pl.id)
it.mouseMoveEvent(sev(QEvent.Type.GraphicsSceneMouseMove, center + QPointF((0.5-cx_now)*W + 3, 0)))
print("snap cx", w.current_item_pos(pl.id)[0], "guide visible", w.guide_v.isVisible())
assert w.current_item_pos(pl.id)[0] == 0.5 and w.guide_v.isVisible()
it.mouseReleaseEvent(sev(QEvent.Type.GraphicsSceneMouseRelease, center))
assert not w.guide_v.isVisible()
# scale with wheel
from PySide6.QtWidgets import QGraphicsSceneWheelEvent
r0 = pl.resolved(w.profile_of(pl.profile_id))["scale"]
we = QGraphicsSceneWheelEvent(QEvent.Type.GraphicsSceneWheel); we.setDelta(120); it.wheelEvent(we)
r1 = pl.resolved(w.profile_of(pl.profile_id))["scale"]; print("scale", r0, "->", r1); assert r1 > r0
# eyedrop
import numpy as np
w.toggle_eyedrop(True)
lay.raw_rgb = np.zeros((it.pixmap().height(), it.pixmap().width(), 3), np.uint8); lay.raw_rgb[...] = (1, 2, 3)
it.mousePressEvent(sev(QEvent.Type.GraphicsSceneMousePress, it.mapToScene(QPointF(2, 2))))
print("picked", w.cur_profile().key_color); assert w.cur_profile().key_color == "#010203"
w.toggle_eyedrop(False)
# background click toggles play, but not in eyedrop
calls = []; w.toggle_play = lambda: calls.append(1)
w.view.backgroundClicked.emit(); assert calls == [1]
w.eyedrop = True; w.view.backgroundClicked.emit(); assert calls == [1]; w.eyedrop = False
# drag & drop forwarding
md = QMimeData(); md.setUrls([QUrl.fromLocalFile(MAIN)])
de = QDragEnterEvent(QPoint(5,5), Qt.DropAction.CopyAction, md, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
w.view.dragEnterEvent(de); print("drag accepted", de.isAccepted()); assert de.isAccepted()
w.view.dragLeaveEvent(QDragLeaveEvent())
got = []; w.handle_video_drop = lambda e: got.append(e)
w.view.dropped.disconnect(); w.view.dropped.connect(w.handle_video_drop)
dr = QDropEvent(QPointF(5,5), Qt.DropAction.CopyAction, md, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
w.view.dropEvent(dr); assert len(got) == 1
# --- timeline: drag placement block
tl = w.timeline; tl.refresh(); app.processEvents()
u0 = len(w._undo_stack); s0 = pl.start
x = None  # точка всередині появи на доріжці
for px in range(tl.width()):
    for py in range(tl.lane_y, tl.lane_y + 2*(tl.lane_h+tl.gap)):
        p_, z = tl.hit(QPointF(px, py))
        if p_ is not None and z == "move": x = (px, py); break
    if x: break
assert x, "поява не знайдена на таймлайні"
QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(*x))
QTest.mouseMove(tl, QPoint(x[0] + int(tl.pps), x[1]))
QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(x[0] + int(tl.pps), x[1]))
print("timeline start", s0, "->", pl.start, "undo", u0, "->", len(w._undo_stack))
assert len(w._undo_stack) == u0 + 1 and pl.start != s0
print("[OK] preview/timeline wiring via EditorContext + signals (real Qt, offscreen)")
os._exit(0)
