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
from tests.qtwait import qwait
app = QApplication([])
import ui.dialogs as D
D.show_notice = lambda *a, **k: print("NOTICE", a[1:3])
from ui.main_window import MainWindow
import ui.mw_project as mp; mp.show_notice = D.show_notice
w = MainWindow(); w.resize(1400, 900); w.show(); app.processEvents()
w._settings["auto_banner"] = False      # автоплашка — tests/test_auto_banner.py
w.load_video(MAIN); app.processEvents()
w.add_profiles_from_paths([BAN]); app.processEvents()
from core.models import Placement, OVERLAY
prof = w.cur_profile()
pl = Placement(profile_id=prof.id, start=2.0, duration=2.0, mode=OVERLAY)
w.project.placements.append(pl); w.refresh_all()
w.seek(2.5, throttle=False)
for _ in range(30): app.processEvents(); qwait(20)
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
# --- прев'ю бере фейди з core/timing.py (як експорт): fade_out довший за D/2 обрізається до D/2
from core.timing import banner_envelope, banner_opacity
pl.fade_in, pl.fade_out = 0.0, 5.0
for loc in (0.5, 1.2, 1.8):
    w.seek(pl.start + loc, throttle=False); app.processEvents()
    exp = banner_opacity(banner_envelope(pl.duration, pl.resolved(w.profile_of(pl.profile_id))), loc)
    print("opacity", loc, round(lay.item.opacity(), 3), "expected", round(exp, 3))
    assert abs(lay.item.opacity() - exp) < 0.03, (loc, lay.item.opacity(), exp)
pl.fade_out = None
# --- повний екран: та сама сцена, плашка одна, редагування працює
from ui.preview import BannerItem
w.seek(pl.start + 0.5, throttle=False); app.processEvents()
w.btn_fullscreen.toggle(); app.processEvents(); qwait(100)
assert w._preview_fs and not w.left_card.isVisible() and not w.right_card.isVisible() and not w.tl_wrap.isVisible()
assert w.btn_safe_zone.isVisible(), "Safe-zone доступна на весь екран"
shown = [i for i in w.scene.items() if isinstance(i, BannerItem) and i.isVisible()]
assert len(shown) == 1, f"плашка має малюватись один раз, а не {len(shown)}"
it = shown[0]; center = it.mapToScene(it.boundingRect().center())
cx0, cy0 = w.current_item_pos(pl.id)
it.mousePressEvent(sev(QEvent.Type.GraphicsSceneMousePress, center))
it.mouseMoveEvent(sev(QEvent.Type.GraphicsSceneMouseMove, center + QPointF(-W * 0.1, H * 0.05), mods=Qt.KeyboardModifier.ShiftModifier))
it.mouseReleaseEvent(sev(QEvent.Type.GraphicsSceneMouseRelease, center))
cx1, cy1 = w.current_item_pos(pl.id); print("fullscreen move", (cx0, cy0), "->", (cx1, cy1))
assert abs(cx1 - (cx0 - 0.1)) < 0.02 and abs(cy1 - (cy0 + 0.05)) < 0.02
w.btn_safe_zone.setChecked(True); assert w.safe_zone.isVisible(); w.btn_safe_zone.setChecked(False)
w.btn_fullscreen.setChecked(False); app.processEvents()
assert not w._preview_fs and w.left_card.isVisible() and w.right_card.isVisible() and w.tl_wrap.isVisible()
print("[OK] fullscreen preview edits the same banner (drawn once), Safe-zone, exit restores panels")
# --- кнопка «На весь екран» — у колонці інструментів, не поверх кадру й Safe-zone (і в звичайному, і на весь екран)
from PySide6.QtCore import QRect
def _frame_rect_global():
    r = w.view.mapFromScene(w.scene.sceneRect()).boundingRect()
    return QRect(w.view.viewport().mapToGlobal(r.topLeft()), r.size())
def _btn_rect_global():
    b = w.btn_fullscreen; return QRect(b.mapToGlobal(QPoint(0, 0)), b.size())
w.btn_safe_zone.setChecked(True)
for b in (w.btn_safe_zone, w.btn_fullscreen, w.btn_clear_v):    # звичайне вікно: усе видно, без «•••»
    assert b.isVisible(), b.toolTip()
assert not hasattr(w, "btn_more") and not hasattr(w, "btn_fit") and w.btn_left_collapse.icon().isNull() is False
w.set_controls_dim(True); assert abs(w._ctrl_fx.opacity() - 0.6) < 1e-6, "поза прев'ю — 60 %, читається"
for fs in (True,):
    w.btn_fullscreen.setChecked(fs); app.processEvents(); qwait(120); w._fit_preview(); app.processEvents()
    assert w.btn_fullscreen.isVisible(), ("кнопка видима", fs)
    assert w.btn_fullscreen.parent() is not w.view and not w.view.isAncestorOf(w.btn_fullscreen)
    fr, br = _frame_rect_global(), _btn_rect_global(); print("fullscreen", fs, "frame", fr, "button", br)
    assert not fr.intersects(br), ("кнопка перекриває кадр", fs, fr, br)
w.btn_fullscreen.setChecked(False); w.btn_safe_zone.setChecked(False); app.processEvents()
print("[OK] fullscreen button lives in the playback row, never over the frame / Safe-zone")
# --- кнопки «Автозаповнення» в шапці більше немає (дублювала «Додати на відео»)
from PySide6.QtWidgets import QAbstractButton
assert not hasattr(w, "btn_autofill")
assert not [b for b in w.findChildren(QAbstractButton) if "Автозаповнення" in (b.text() + b.toolTip())], "кнопка «Автозаповнення»"
print("[OK] no «Автозаповнення» button")
# --- перетягування картки плашки з бібліотеки на прев'ю (затиснута ЛКМ)
from ui.common import BANNER_MIME
from PySide6.QtGui import QMouseEvent
plw = w.profile_list
card = next(plw.item(i) for i in range(plw.count()) if plw.item(i).data(Qt.ItemDataRole.UserRole) == prof.id)
started = []; plw.start_banner_drag = lambda it_, pid: started.append(pid)
cpos = plw.visualItemRect(card).center()
def move_with(btn, d):
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(cpos + QPoint(d, 0)), QPointF(plw.viewport().mapToGlobal(cpos + QPoint(d, 0))),
                     Qt.MouseButton.NoButton, btn, Qt.KeyboardModifier.NoModifier)
    app.sendEvent(plw.viewport(), ev)
QTest.mousePress(plw.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, cpos)
assert w.current_profile_id == prof.id, "клік ЛКМ вибирає картку, як і раніше"
move_with(Qt.MouseButton.LeftButton, 1); assert started == [], "рух менший за поріг — не перетягування"
move_with(Qt.MouseButton.LeftButton, 30)
QTest.mouseRelease(plw.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, cpos)
print("left-drag started", started); assert started == [prof.id], "ЛКМ + рух починає перетягування картки"
QTest.mousePress(plw.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, cpos)
move_with(Qt.MouseButton.RightButton, 30)
QTest.mouseRelease(plw.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, cpos)
assert started == [prof.id], "ПКМ більше не перетягує"
menus = []; plw.customContextMenuRequested.disconnect(); plw.customContextMenuRequested.connect(lambda pos_: menus.append(pos_))
from PySide6.QtGui import QContextMenuEvent
app.sendEvent(plw.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, cpos, plw.viewport().mapToGlobal(cpos))); assert len(menus) == 1, "ПКМ — меню"
w.view.dropped.disconnect(); w.view.dropped.connect(w.on_view_drop)
_mds = []                                   # QMimeData живе, поки живе подія (інакше — падіння в Qt)
def bmd():
    m = QMimeData(); m.setData(BANNER_MIME, prof.id.encode()); _mds.append(m); return m
def view_pt(fx, fy):
    return QPointF(w.view.mapFromScene(QPointF(fx * W, fy * H)))
real_dur = w.info.duration; w.info.duration = 40.0          # 10-секундне тестове відео: щоб місце було поза хвостом
# налаштування діалогу «Додати на відео» цього профілю + позиція з останнього використання
prof.auto_mode = "pause"; prof.default_duration = 3.0; prof.auto_start = 2.0; prof.auto_interval = 11.0      # на таймлайні 2, 13, 24 = у часі відео 2, 10, 18
prof.auto_smart_pause = False; prof.auto_replace = True
from core.timing import set_pause_video_min
set_pause_video_min(0)          # тут перевіряємо інше: потрібні щільні Pause (мінімум відео після Pause — у test_timing)
prof.last_used = dict(cx=0.3, cy=0.2, scale=0.45, fade_in=0.4)
w.selected_id = None; w.project.placements = []; w.refresh_all()
w.seek(3.0, throttle=False); app.processEvents()
u0 = len(w._undo_stack)
de = QDragEnterEvent(view_pt(0.8, 0.8).toPoint(), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
w.view.dragEnterEvent(de); assert de.isAccepted() and w.drop_overlay.isVisible() and w.drop_overlay._banner is not None, "підсвітка скидання плашки"
box = w.drop_overlay._banner[0]; exp_c = view_pt(0.3, 0.2)
assert abs(box.center().x() - exp_c.x()) < 3 and abs(box.center().y() - exp_c.y()) < 3, "рамка — там, де плашка була востаннє"
dr = QDropEvent(view_pt(0.8, 0.8), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
w.view.dropEvent(dr); app.processEvents()
assert not w.drop_overlay.isVisible() and len(w._undo_stack) == u0 + 1, "уся розстановка — один крок Ctrl+Z"
nodid = lambda pls: [{k: v for k, v in x.__dict__.items() if k != "id"} for x in pls]
dropped = nodid(w.project.placements)
print("drop fill:", [(x["start"], x["duration"], x["mode"]) for x in dropped])
assert [x["start"] for x in dropped] == [2.0, 10.0, 18.0] and all(x["mode"] == "pause" for x in dropped)
r = w.project.placements[0].resolved(prof)
assert (r["cx"], r["cy"], r["scale"], r["fade_in"]) == (0.3, 0.2, 0.45, 0.4), "позиція, розмір, ефекти — з останнього використання"
# той самий результат, що діалог → «На всю довжину відео» (той самий код)
w.project.placements = []; w.refresh_all()
import ui.dialogs.autofill as AF
_orig_exec = AF.AutoFillDialog.exec
AF.AutoFillDialog.exec = lambda self_: (self_._done("full"), True)[1]
w.current_profile_id = prof.id; w.add_placement(); app.processEvents()
AF.AutoFillDialog.exec = _orig_exec
assert nodid(w.project.placements) == dropped, "перетягування = діалог «На всю довжину відео»"
# «Замінити попередні появи» увімкнено — старі появи профілю замінюються; вимкнено — додаються
before = len(w.project.placements)
w.view.dropEvent(QDropEvent(view_pt(0.5, 0.5), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
assert len(w.project.placements) == before, "replace: не дублює"
prof.auto_replace = False
w.fill_profile_full(prof)                    # діалог; перетягування замінює завжди (test_batch_fixes)
assert len(w.project.placements) == before, "без replace: нові Pause не накладаються на наявні Pause"
assert "немає місця" in w.statusBar().currentMessage()
prof.auto_replace = True
# подвійний клік по картці — те саме
w.project.placements = []; w.refresh_all()
# картку беремо заново: мініатюра, що догрузилась у фоні, перебудовує список (старий item уже видалено)
card = next(plw.item(i) for i in range(plw.count()) if plw.item(i).data(Qt.ItemDataRole.UserRole) == prof.id)
plw.itemDoubleClicked.emit(card); app.processEvents()
assert nodid(w.project.placements) == dropped, "подвійний клік = перетягування"
# коротке відео, усе в захисному хвості: «хоча б одна плашка» — рівно одна Pause на першому таймінгу
w.info.duration = real_dur; w.project.placements = []; w.refresh_all()
w.view.dropEvent(QDropEvent(view_pt(0.5, 0.5), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
print("tail drop:", w.statusBar().currentMessage().encode("unicode_escape")[:60])
assert [x.start for x in w.project.placements] == [2.0], "коротке відео — одна Pause"
# профіль запам'ятовує, як появу змінили
w.info.duration = 40.0; w.view.dropEvent(QDropEvent(view_pt(0.5, 0.5), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
new = w.project.placements[0]
new.cx, new.cy, new.scale = 0.6, 0.7, 0.35; w.selected_id = new.id; w.mark_dirty()
assert prof.last_used["cx"] == 0.6 and prof.last_used["cy"] == 0.7 and prof.last_used["scale"] == 0.35
w.selected_id = None
w.view.dropEvent(QDropEvent(view_pt(0.1, 0.1), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
r2 = w.project.placements[-1].resolved(prof)
assert (r2["cx"], r2["cy"], r2["scale"]) == (0.6, 0.7, 0.35), "наступні появи — там, де була попередня"
w.info.duration = real_dur
w.project.placements = [pl]; w.selected_id = None; w.refresh_all()
prof.last_used = {}; prof.auto_mode = "pause"
print("[OK] drag / double-click = «На всю довжину відео» with the dialog's saved settings; replace; one undo; tail guard")
# --- захисний хвіст 15 с — лише для Pause; Overlay — будь-де, якщо доіграє до кінця відео
from core.models import PAUSE
D_ = w.info.duration                                   # 10-секундне тестове відео: усе — у хвості Pause
assert w._place_manual(D_ - 1.0, 2.0, PAUSE) is None and "Pause" in w.statusBar().currentMessage()
assert w._place_manual(2.0, 2.0, OVERLAY) == (2.0, 2.0)
assert w._place_manual(D_ - 1.0, 2.0, OVERLAY) == (D_ - 1.0, 1.0), "Overlay обрізається кінцем відео"
assert w._place_manual(1.0, D_ + 1.0, OVERLAY) == (1.0, round(D_ - 1.0, 2)), "довший за відео — теж обрізається"
# перемикання Overlay → Pause у хвості відхиляється, режим лишається
w.selected_id = pl.id; w.refresh_all(); app.processEvents(); assert pl.mode == OVERLAY
w.set_placement_attr("mode", PAUSE); app.processEvents()
print("mode switch:", pl.mode); assert pl.mode == OVERLAY and "Режим не змінено" in w.statusBar().currentMessage()
# таймлайн: Overlay не перетягується за кінець відео
tl = w.timeline; tl.refresh(); app.processEvents()
x = None
for px in range(tl.width()):
    for py in range(tl.lane_y, tl.lane_y + 2*(tl.lane_h+tl.gap)):
        p_, z = tl.hit(QPointF(px, py))
        if p_ is pl and z == "move": x = (px, py); break
    if x: break
assert x, "поява не знайдена на таймлайні"
QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(*x))
QTest.mouseMove(tl, QPoint(x[0] + int(tl.pps * 30), x[1]))
QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(x[0] + int(tl.pps * 30), x[1]))
print("timeline overlay end", pl.start + pl.duration, "video", D_); assert pl.start + pl.duration <= D_ + 1e-6
assert abs(pl.start + pl.duration - D_) < 0.02 and pl.duration < 1.0, "Overlay заходить до самого кінця й обрізається"
# інспектор: старт і тривалість Overlay обрізаються кінцем відео; типова тривалість профілю від цього не коротшає
w.selected_id = pl.id; w.refresh_all(); prof.default_duration = 5.0
w.set_placement_attr("start", 2.0); w.set_placement_attr("duration", 5.0); app.processEvents()
assert (pl.start, pl.duration) == (2.0, 5.0)
w.set_placement_attr("start", round(D_ - 2.0, 2)); app.processEvents()
assert abs(pl.duration - 2.0) < 0.02 and prof.default_duration == 5.0, (pl.duration, prof.default_duration)
w.set_placement_attr("start", D_ + 5.0); app.processEvents()
assert pl.start < D_ and pl.start + pl.duration <= D_ + 0.01
w.set_placement_attr("start", 2.0); app.processEvents(); w.selected_id = None
# Overlay перетягуванням на 10-секундне відео (хвіст Pause тут — усе відео): ставиться до самого кінця, останній обрізається
prof.auto_mode = OVERLAY; prof.auto_replace = False; prof.default_duration = 3.0; prof.auto_interval = 7.0
kept2 = list(w.project.placements)          # перетягування їх замінює — повертаємо після перевірки
dr = QDropEvent(view_pt(0.5, 0.5), Qt.DropAction.CopyAction, bmd(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
w.view.dropEvent(dr); app.processEvents()
ovs = list(w.project.placements); print("overlay drop", [(x.start, x.duration, x.mode) for x in ovs])
assert ovs and all(x.mode == OVERLAY and x.start + x.duration <= D_ + 1e-3 for x in ovs)
assert [(x.start, round(x.duration, 1)) for x in ovs] == [(2.0, 3.0), (9.0, round(D_ - 9.0, 1))]
w.project.placements = kept2; prof.auto_mode = PAUSE; prof.auto_replace = True; w.refresh_all()
print("[OK] tail guard 15 s for Pause only; Overlay to the very end, cut by the end of video")
# --- тривалість ≤ довжини плашки: автовиправлення, пресети, «Макс», повзунок, нова плашка = уся довжина
BAN8 = os.path.join(TMP, "ban8.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=320x180:r=30:d=8.1", BAN8], check=True)
w.add_profiles_from_paths([BAN8]); app.processEvents()
p8 = w.cur_profile(); print("new banner default duration", p8.default_duration)
assert abs(p8.default_duration - 8.1) < 0.05, "нова відеоплашка: за замовчуванням уся її довжина"
pl8 = Placement(profile_id=p8.id, start=1.0, duration=3.0, mode=OVERLAY)
w.project.placements.append(pl8); w.selected_id = pl8.id; w.refresh_all(); app.processEvents()
df = w.dur_field; mx = df.max_len; assert mx is not None and abs(mx - 8.1) < 0.05, mx
_msgs = []; w.statusBar().messageChanged.connect(_msgs.append)   # фонові повідомлення (проксі, мініатюри) можуть перебити
df.spin.setFocus(); df.spin.selectAll(); QTest.keyClicks(df.spin, "9"); QTest.keyClick(df.spin, Qt.Key.Key_Return)
app.processEvents(); print("typed 9 ->", df.value(), pl8.duration, "|", w.statusBar().currentMessage())
assert abs(df.value() - mx) < 1e-6 and abs(pl8.duration - mx) < 1e-6, "9 с виправлено на довжину плашки"
assert any("обмежено довжиною плашки" in m_ for m_ in _msgs)
b6 = dict(df.presets)[6.0]; b6.click(); assert abs(pl8.duration - 6.0) < 1e-6
over = [b for v, b in df.presets if v > mx]
assert not over or all(not b.isEnabled() for b in over)
df.set_value_clamped(12.0); assert abs(pl8.duration - mx) < 1e-6, "програмний пресет понад максимум обрізається"
df.slider.setValue(40); app.processEvents(); assert abs(pl8.duration - 4.0) < 1e-6, "повзунок → поле"
df.spin.setValue(5.5); assert df.slider.value() == 55, "поле → повзунок"
assert df.b_max.isVisibleTo(df) and df.slider.isVisibleTo(df)
df.b_max.click(); assert abs(pl8.duration - mx) < 1e-6, "«Макс» = уся довжина плашки"
# 3-секундна плашка: пресети 5/6/8 сірі з підказкою
w.selected_id = pl.id; w.refresh_all(); app.processEvents()
grey = [v for v, b in df.presets if not b.isEnabled()]; print("disabled presets for 3 s banner", grey, df.max_len, w.selected_id == pl.id, pl in w.project.placements)
assert grey == [5.0, 6.0, 8.0] and "Довше за плашку" in df.presets[-1][1].toolTip()
df.set_max(None); assert not df.b_max.isVisibleTo(df) and not df.slider.isVisibleTo(df), "зображення: без «Макс» і повзунка"
w.refresh_all()
print("[OK] duration clamp: 9 -> max, presets, Max, slider, new banner default")
p8.auto_smart_pause, p8.auto_snap_radius, p8.auto_replace = False, 2.5, False
dlg = D.AutoFillDialog(w, p8, 60.0, OVERLAY); dlg.show(); app.processEvents()
assert not dlg.smart_pause.isChecked() and dlg.snap_rad.value() == 2.5 and not dlg.replace.isChecked(), "діалог — із збережених налаштувань"
ds = dlg.dur_field.spin; ds.setFocus(); ds.selectAll(); QTest.keyClicks(ds, "9"); QTest.keyClick(ds, Qt.Key.Key_Tab)
app.processEvents(); print("autofill typed 9 ->", ds.value(), "|", dlg.lbl_dur_hint.text())
assert abs(ds.value() - 8.1) < 0.05 and "обмежено" in dlg.lbl_dur_hint.text()
assert dlg.dur_field.b_max.isVisibleTo(dlg.dur_field) and dict(dlg.dur_field.presets)[8.0].isEnabled()
dlg.reject()
print("[OK] autofill duration field clamps too")
# --- пачка з 2 відео: велика кнопка — плашки на всіх відео, менша — лише на цьому; один Ctrl+Z повертає все
import shutil
MAIN2 = os.path.join(TMP, "main2.mp4"); shutil.copy(MAIN, MAIN2)
w.set_video_queue([MAIN, MAIN2]); app.processEvents()
for _ in range(20): app.processEvents(); qwait(20)
assert w.act_clear_cur.isVisible() and w.act_clear_all.isVisible() and w.act_clear_all.text() == "Видалити на всіх відео (2)"
mk = lambda s_, m_, cx_: Placement(profile_id=prof.id, start=s_, duration=1.5, mode=m_, cx=cx_, cy=0.3, scale=0.4, fade_in=0.2)
w.project.placements = [mk(1.0, OVERLAY, 0.2), mk(4.0, OVERLAY, 0.7)]
w._queue_placements[MAIN2] = [mk(2.0, OVERLAY, 0.4)]
w.refresh_all(); w._refresh_queue_ui()
dump = lambda pls: [x.__dict__.copy() for x in pls]
before_cur, before_2 = dump(w.project.placements), dump(w._queue_placements[MAIN2])
asked = []; mp.ask_confirm = lambda *a_: (asked.append(a_[2]), True)[1]
w.act_clear_all.trigger(); app.processEvents()
print("batch clear:", len(asked), w.statusBar().currentMessage().encode("unicode_escape")[:40])
assert asked and "всіх 2 відео" in asked[0]
assert w.project.placements == [] and w._queue_placements[MAIN2] == []
assert "Видалено 3 плашок на 2 відео" in w.statusBar().currentMessage()
w.undo(); app.processEvents()
assert dump(w.project.placements) == before_cur and dump(w._queue_placements[MAIN2]) == before_2, "Ctrl+Z повертає обидва таймлайни"
w.redo(); assert w.project.placements == [] and w._queue_placements[MAIN2] == [], "Ctrl+Y видаляє знову"
w.undo(); assert dump(w.project.placements) == before_cur and dump(w._queue_placements[MAIN2]) == before_2
# менша кнопка — лише поточне відео
w.act_clear_cur.trigger(); app.processEvents()
assert w.project.placements == [] and dump(w._queue_placements[MAIN2]) == before_2
w.undo(); assert dump(w.project.placements) == before_cur
# undo після переходу на інше відео пачки теж повертає правильні таймлайни
w.act_clear_all.trigger(); app.processEvents(); w.step_queue(1); app.processEvents()
assert w.orig_video == MAIN2 and w.project.placements == []
w.undo(); app.processEvents()
assert dump(w.project.placements) == before_2 and dump(w._queue_placements[MAIN]) == before_cur
# --- окрема історія Ctrl+Z для кожного відео пачки
w.step_queue(-1); app.processEvents(); assert w.orig_video == MAIN
v1_before = dump(w.project.placements); v2_before = dump(w._queue_placements[MAIN2])
w.delete_placement(w.project.placements[0].id); v1_after = dump(w.project.placements)
assert len(v1_after) == len(v1_before) - 1
w.step_queue(1); app.processEvents(); assert w.orig_video == MAIN2
v2_now = dump(w.project.placements)
w.undo(); app.processEvents()
print("video2 after Ctrl+Z", len(w.project.placements), "was", len(v2_now))
assert dump(w.project.placements) == v2_now, "Ctrl+Z на відео 2 не чіпає його і не переносить зміну відео 1"
assert dump(w._queue_placements[MAIN]) == v1_after
w.step_queue(-1); app.processEvents(); assert w.orig_video == MAIN
w.undo(); app.processEvents()
assert dump(w.project.placements) == v1_before, "повернулись на відео 1 — Ctrl+Z скасовує його зміну"
w.redo(); assert dump(w.project.placements) == v1_after; w.undo()
# масове видалення з відео 1, Ctrl+Z з відео 2 — повертає обидва; на відео 1 запис зникає
v1_full, v2_full = dump(w.project.placements), dump(w._queue_placements.get(MAIN2, []))
w.act_clear_all.trigger(); app.processEvents()
w.step_queue(1); app.processEvents(); assert w.project.placements == []
w.undo(); app.processEvents()
assert dump(w.project.placements) == v2_full and dump(w._queue_placements[MAIN]) == v1_full, "один Ctrl+Z з будь-якого відео"
w.step_queue(-1); app.processEvents()
assert dump(w.project.placements) == v1_full and not any(e[2] is not None for e in w._undo_stack), "запис масового видалення не дублюється"
print("[OK] per-video undo history in a batch; bulk delete undoable from any video")
# --- очищені відео експортуються без плашок; після кнопки «Експорт» — попередження зі списком
w.act_clear_all.trigger(); app.processEvents()
assert w.cleared_videos([MAIN, MAIN2]) == {MAIN, MAIN2}
labels = [w.queue_list.item(i).text() for i in range(w.queue_list.count())]
print("queue labels", [x.encode("unicode_escape") for x in labels]); assert all("без плашок" in x for x in labels)
from core.batch import files_without_banners, will_autofill
assert files_without_banners([MAIN, MAIN2], {}, [prof], {MAIN2}) == [MAIN2]
assert will_autofill(MAIN, {}, [prof]) and not will_autofill(MAIN, {}, [prof], {MAIN}) and not will_autofill(MAIN, {}, [])
import ui.export_dialog as ED
from ui.dialogs import notify as NT
planned_calls = []
ED.plan_jobs = lambda *a_, **k_: (planned_calls.append(set(k_.get("keep_empty", ()))), [])[1]
ED.run_batch = lambda *a_, **k_: None
shown = []
def fake_confirm(answer):
    def f(parent, names):
        shown.append(list(names)); return answer
    return f
w._open_export_dialog = lambda files, saved, used, single_out=None, keep_empty=None: shown.append(("open", set(keep_empty or ())))
w.batch_export(); assert shown[-1] == ("open", {MAIN, MAIN2}), "у діалог експорту передано очищені відео"
dlg = ED.ExportDialog(w, [MAIN, MAIN2], dict(w.library.profiles), {}, [prof], ui_state={}, keep_empty={MAIN2})
dlg.folder = TMP
import ui.dialogs as UD
UD.confirm_no_banner_export = fake_confirm(False)
dlg._start(); assert shown[-1] == ["main2.mp4"] and dlg.worker is None and not planned_calls, "«Скасувати» — експорт не починається"
UD.confirm_no_banner_export = fake_confirm(True)
dlg._start()
for _ in range(50):
    app.processEvents(); qwait(20)
    if planned_calls: break
print("export planned keep_empty", planned_calls); assert planned_calls == [{MAIN2}], "«Експортувати» — очищене відео без плашок"
dlg.worker.wait(2000); dlg.reject()
# справжнє вікно попередження: список назв, «Скасувати» → False
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QListWidget, QPushButton
seen = {}
def _answer():
    d = app.activeModalWidget(); lst = d.findChild(QListWidget, "no_banner_list")
    seen["names"] = [lst.item(i).text() for i in range(lst.count())]
    next(b for b in d.findChildren(QPushButton) if b.text() == "Скасувати").click()
QTimer.singleShot(200, _answer)
assert NT.confirm_no_banner_export(w, ["a.mp4", "b.mp4"]) is False and seen["names"] == ["a.mp4", "b.mp4"]
# плашку додали знову — відео знову звичайне
w.project.placements = [mk(1.0, OVERLAY, 0.5)]; w.mark_dirty()
assert w.orig_video not in w._queue_cleared
print("[OK] cleared videos export without banners; warning dialog lists them; cancel aborts")
# одне відео: лише велика кнопка, як раніше
w.clear_queue(); w._refresh_queue_ui(); app.processEvents()
assert w.act_clear_cur.isVisible() and not w.act_clear_all.isVisible()
print("[OK] batch: delete banners on all videos / this video, one Ctrl+Z restores every timeline")
os._exit(0)
