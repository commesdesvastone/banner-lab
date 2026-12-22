"""Налаштування програми: core/settings.py (settings.json), дія кожного налаштування і вікно «Налаштування…»
(Меню ▾, Ctrl+,). Запуск: python tests/test_settings.py"""
import json
import os
import sys
import tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_settings_")

from core import exporter, timing
from core.models import OVERLAY, PAUSE
from core.settings import (DEFAULTS, apply_core_settings, load_settings, save_settings,
                           settings_path)

# --- core: збереження/читання, пошкоджений файл, неприпустимі значення
tmp = os.path.join(tempfile.mkdtemp(), "settings.json")
assert load_settings(tmp) == DEFAULTS, "файлу немає — значення за замовчуванням"
assert DEFAULTS == {"auto_update_check": True, "autosave_s": 60, "export_folder": "",
                    "hw_accel": True, "warn_no_banner": True, "tail_guard_s": 15, "pause_video_min_s": 15, "auto_banner": True,
                    "export_parallel": 0, "fast_preview": True}, "типові = поточна поведінка"
full = {"auto_update_check": False, "autosave_s": 300, "export_folder": "D:\\out",
        "hw_accel": False, "warn_no_banner": False, "tail_guard_s": 30, "pause_video_min_s": 20, "auto_banner": False,
        "export_parallel": 3, "fast_preview": False, "future_key": 7}
save_settings(full, tmp)
assert load_settings(tmp) == full, "round-trip усіх ключів, невідомі ключі зберігаються"
with open(tmp, "w", encoding="utf-8") as fh:
    fh.write("{ це не json")
assert load_settings(tmp) == DEFAULTS, "пошкоджений файл — значення за замовчуванням"
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump({"launch_mode": "fullscreen", "auto_update_check": "так", "autosave_s": 45, "export_folder": 5,
               "hw_accel": None, "warn_no_banner": 1, "tail_guard_s": "15"}, fh)
s = load_settings(tmp)
assert {k: s[k] for k in DEFAULTS} == DEFAULTS, ("неприпустимі значення — типові", s)
for raw, exp in ((-5, 0), (90, 60), (12.4, 12), (True, 15)):
    save_settings({"tail_guard_s": raw}, tmp); assert load_settings(tmp)["tail_guard_s"] == exp, (raw, exp)
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump([1, 2], fh)
assert load_settings(tmp) == DEFAULTS
# компактний режим прибрано: старий ключ «Режим запуску» з settings.json просто відкидається, без помилок
for old in ("compact", "normal", "last", "fullscreen", 5):
    save_settings({"launch_mode": old, "autosave_s": 120}, tmp)
    s = load_settings(tmp); assert "launch_mode" not in s and s["autosave_s"] == 120, s
print("[OK] settings.json: defaults, round-trip, corrupt file, invalid values, legacy launch_mode ignored")

# --- хвіст Pause: core/timing бере налаштоване значення (типово 15 с)
assert timing.tail_guard() == 15.0
assert timing.fit_before_tail(40.0, 3.0, PAUSE, 60.0) == 3.0          # 40 < 60-15
apply_core_settings({"tail_guard_s": 30})
assert timing.tail_guard() == 30.0 and timing.tail_guard_start(60.0) == 30.0
assert timing.fit_before_tail(40.0, 3.0, PAUSE, 60.0) is None, "Pause у новому хвості 30 с — не ставиться"
assert timing.place_manual(40.0, 3.0, PAUSE, 60.0) is None
assert timing.place_manual(40.0, 3.0, OVERLAY, 60.0) == (40.0, 3.0), "Overlay хвіст не стосується"
assert abs(timing.latest_start(3.0, PAUSE, 60.0) - 27.0) < 1e-9, "Pause має закінчитися до хвоста"
assert timing.fit_before_tail(40.0, 3.0, PAUSE, 60.0, guard=15.0) == 3.0, "явний guard має пріоритет"
apply_core_settings({"tail_guard_s": 0})
assert timing.place_manual(57.0, 3.0, PAUSE, 60.0) == (57.0, 3.0), "0 — без хвоста (лише до кінця відео)"
from core.pattern import auto_fill_profile
from core.models import BannerProfile
prof = BannerProfile(name="P", path="x.mp4", default_duration=5.0, auto_interval=20.0,
                     auto_start=1.0)
for guard, last_max in ((15, 45.0), (40, 20.0)):
    apply_core_settings({"tail_guard_s": guard})
    pls = auto_fill_profile(prof, 60.0, PAUSE)
    assert pls and max(p.start for p in pls) < last_max, (guard, [p.start for p in pls])
apply_core_settings(DEFAULTS)
assert timing.tail_guard() == 15.0
print("[OK] tail guard: configured value used by timing/pattern; Overlay unaffected; 0 = no limit")

# --- апаратне прискорення: вимкнено — лише програмне декодування і libx264
seen: list = []
_orig_build, _orig_run, _orig_pub = exporter.build_plan, exporter.run_export, exporter._publish
class _P:
    encoder_label = "X"
def _fake_build(*a, hwdec=False, **k):
    seen.append(hwdec)
    if hwdec:
        raise RuntimeError("GPU збій")
    return _P()
exporter.build_plan, exporter.run_export, exporter._publish = _fake_build, lambda *a, **k: None, lambda *a: None
try:
    assert exporter.hw_accel_enabled() is True
    exporter._export_one_impl(None, {}, None, "o.mp4")
    assert seen == [True, False], "типово: спершу HW decode, потім відкат"
    seen.clear(); apply_core_settings({"hw_accel": False})
    assert exporter.hw_accel_enabled() is False
    exporter._export_one_impl(None, {}, None, "o.mp4")
    assert seen == [False], "вимкнено — одразу програмне декодування"
    assert exporter.active_encoder() == exporter.CPU_TURBO
    assert exporter._encoder_args("auto", 18, "veryfast")[0].startswith("CPU · libx264")
    from core.batch import default_workers
    assert default_workers() == 1
finally:
    exporter.build_plan, exporter.run_export, exporter._publish = _orig_build, _orig_run, _orig_pub
    apply_core_settings(DEFAULTS)
print("[OK] hw acceleration: on = HW decode with fallback; off = software decode + libx264")

# --- кеш прев'ю: розмір і очищення
from core.keycache import clear_disk_cache, disk_cache_size
cdir = Path(tempfile.mkdtemp())
(cdir / "a.npy").write_bytes(b"0" * 3000); (cdir / "a.json").write_text("{}")
(cdir / "b.npy").write_bytes(b"0" * 1000); (cdir / "b.json").write_text("{}")
assert disk_cache_size(cdir) == 4004
freed, skipped = clear_disk_cache(cdir)
assert freed == 4004 and skipped == 0 and disk_cache_size(cdir) == 0 and not list(cdir.iterdir())
assert disk_cache_size(cdir / "немає") == 0
print("[OK] preview cache: size and clear")

# --- UI
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtCore import QTimer
app = QApplication([])
from ui.main_window import MainWindow
from ui.dialogs import SettingsDialog
from ui.dialogs.settings import SECTIONS
import ui.dialogs as dialogs_pkg

# старі settings.json / ui_state з компактним режимом відкриваються без помилок; колонка — як була згорнута
from core.store import load_ui_state, save_ui_state
for mode in ("compact", "normal"):
    with open(settings_path(), "w", encoding="utf-8") as fh:
        json.dump({"launch_mode": mode}, fh)
    st = load_ui_state(); st["compact"] = True; st["left_collapsed"] = mode == "compact"; save_ui_state(st)
    w = MainWindow(); app.processEvents()
    assert not hasattr(w, "toggle_compact") and not hasattr(w, "btn_compact")
    assert w._left_collapsed is (mode == "compact") and w.left_rail.isVisibleTo(w) is (mode == "compact"), mode
    w.close(); w.deleteLater(); app.processEvents()
st = load_ui_state(); st["left_collapsed"] = False; save_ui_state(st)

# автоперевірка оновлень і автозбереження під час запуску
upd_calls: list = []
_orig_check = MainWindow.check_updates_silent
MainWindow.check_updates_silent = lambda self: upd_calls.append(self)
for auto, exp_calls in ((False, 0), (True, 1)):
    upd_calls.clear()
    save_settings({"auto_update_check": auto, "autosave_s": 30 if auto else 0,
                   "tail_guard_s": 20, "hw_accel": not auto})
    w = MainWindow()
    import time as _t
    t_end = _t.monotonic() + 1.9
    while _t.monotonic() < t_end:
        app.processEvents(); _t.sleep(0.02)
    assert sum(x is w for x in upd_calls) == exp_calls, (auto, upd_calls)
    assert w._upd_timer.isActive() is auto
    assert w._autosave_timer.isActive() is auto and (not auto or w._autosave_timer.interval() == 30_000)
    assert timing.tail_guard() == 20.0 and exporter.hw_accel_enabled() is (not auto), "core-налаштування застосовано"
    w.close(); w.deleteLater(); app.processEvents()
MainWindow.check_updates_silent = _orig_check
save_settings({}); apply_core_settings(DEFAULTS)
print("[OK] startup: auto update check / 6 h timer, autosave interval, tail guard, hw accel from settings.json")

w = MainWindow(); w.show(); app.processEvents()
menu = w.btn_proj.menu()
texts = [a.text() for a in menu.actions()]
assert any(t.startswith("Налаштування…") for t in texts), texts
for gone in ("Перевірити оновлення", "Зберегти звіт про помилку", "Відкрити папку журналів"):
    assert not any(t.startswith(gone) for t in texts), f"«{gone}» перенесено у вікно налаштувань"

# вікно: розділи, значення з файлу, кнопки
cache_dir = Path(tempfile.mkdtemp()); (cache_dir / "c.npy").write_bytes(b"0" * 5 * 1024 * 1024)
(cache_dir / "c.json").write_text("{}")
d = SettingsDialog(w, cache_dir=cache_dir)
assert [d.nav.item(i).text() for i in range(d.nav.count())] == list(SECTIONS) == \
    ["Загальне", "Експорт", "Плашки", "Сховище", "Про програму"]
assert d.stack.count() == 5 and d.windowTitle() == "Налаштування"
for i in range(5):
    d.nav.setCurrentRow(i); assert d.stack.currentIndex() == i
assert not hasattr(d, "launch_radios"), "«Режим запуску» прибрано"
assert d.k_update.isChecked() and d.k_hw.isChecked() and d.k_warn.isChecked()
assert d.c_autosave.currentData() == 60 and d.s_tail.value() == 15
assert [d.c_autosave.itemData(i) for i in range(d.c_autosave.count())] == [0, 30, 60, 120, 300]
assert d.s_tail.minimum() == 0 and d.s_tail.maximum() == 60
names = [b.text() for b in d.findChildren(QPushButton)]
for b in ("Перевірити оновлення", "Звіт про помилку", "Відкрити папку журналів", "Очистити кеш прев'ю",
          "OK", "Скасувати", "Застосувати", "Вибрати…", "Скинути"):
    assert b in names, (b, names)
assert not d.b_apply.isEnabled(), "без змін «Застосувати» неактивна"
assert "5.0 МБ" in d.lbl_cache.text(), d.lbl_cache.text()

# очищення кешу: підтвердження «Ні» — нічого; «Так» — видалено, розмір оновився
import ui.dialogs.notify as notify_mod
_orig_ask = notify_mod.ask_confirm
notify_mod.ask_confirm = lambda *a, **k: False
d._clear_cache(); assert (cache_dir / "c.npy").exists()
notify_mod.ask_confirm = lambda *a, **k: True
d._clear_cache(); assert not (cache_dir / "c.npy").exists()
assert "0 КБ" in d.lbl_cache.text() and not d.b_cache.isEnabled()
notify_mod.ask_confirm = _orig_ask

# «Застосувати»: зберегти й застосувати без закриття
out_dir = tempfile.mkdtemp()
d.k_update.setChecked(False)
d.c_autosave.setCurrentIndex(d.c_autosave.findData(120)); d._set_folder(out_dir)
d.k_hw.setChecked(False); d.k_warn.setChecked(False); d.s_tail.setValue(25); d.s_after.setValue(18)
assert d.b_apply.isEnabled()
d.applied.connect(w.apply_settings)
d.b_apply.click()
saved = load_settings(settings_path())
assert saved == {**DEFAULTS, "auto_update_check": False, "autosave_s": 120,
                 "export_folder": out_dir, "hw_accel": False, "warn_no_banner": False, "tail_guard_s": 25,
                 "pause_video_min_s": 18}, saved
assert timing.pause_video_min() == 18.0
assert not d.b_apply.isEnabled() and d.isVisible() is False   # діалог не відкривався exec — просто не закрито
assert w._settings == saved and timing.tail_guard() == 25.0 and exporter.hw_accel_enabled() is False
assert not w._upd_timer.isActive() and w._autosave_timer.interval() == 120_000
d.b_folder_reset.click(); assert d._folder == "" and d.b_apply.isEnabled()

# папка експорту і попередження в діалозі експорту
from ui.export_dialog import ExportDialog
ed = ExportDialog(w, ["a.mp4"], {}, {}, [], ui_state={"export_folder": "C:\\last"}, settings=w._settings)
assert ed.folder == out_dir, "папка з налаштувань має пріоритет над останньою"
ed2 = ExportDialog(w, ["a.mp4"], {}, {}, [], ui_state={"export_folder": "C:\\last"}, settings={})
assert ed2.folder == "C:\\last", "не задано — остання використана"
asked: list = []
_orig_conf = dialogs_pkg.confirm_no_banner_export
dialogs_pkg.confirm_no_banner_export = lambda parent, names: (asked.append(names), False)[1]
assert ed._confirm_empty() is True and asked == [], "попередження вимкнено — без діалогу"
ed3 = ExportDialog(w, ["a.mp4"], {}, {}, [], ui_state={}, settings=DEFAULTS)
assert ed3._confirm_empty() is False and asked == [["a.mp4"]], "типово — попереджаємо"
dialogs_pkg.confirm_no_banner_export = _orig_conf
for x in (ed, ed2, ed3):
    x.deleteLater()

# підказка в «Додати на відео» показує поточне значення хвоста
from ui.dialogs.autofill import AutoFillDialog
from PySide6.QtWidgets import QLabel
af = AutoFillDialog(w, BannerProfile(name="Q", path="x.mp4"), 60.0, PAUSE)
assert any("останні 25 с" in lb.text() for lb in af.findChildren(QLabel)), "підказка з налаштованим хвостом"
af.deleteLater()
apply_core_settings(DEFAULTS)

# Ctrl+, відкриває вікно, «Скасувати» нічого не змінює; OK зберігає
seen = {}
def _cancel():
    dlg = app.activeModalWidget(); seen["title"] = dlg.windowTitle()
    dlg.s_tail.setValue(5)
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Скасувати").click()
QTimer.singleShot(200, _cancel)
w.act_settings.trigger()
assert seen.get("title") == "Налаштування" and load_settings()["tail_guard_s"] == 25
def _ok():
    dlg = app.activeModalWidget(); dlg.s_tail.setValue(10); dlg.b_ok.click()
QTimer.singleShot(200, _ok)
w.act_settings.trigger()
assert load_settings()["tail_guard_s"] == 10 and timing.tail_guard() == 10.0, "OK — зберегти й застосувати"
apply_core_settings(DEFAULTS)
print("[OK] Settings window: sections, values, apply/OK/cancel, cache clear, export folder, warning, hint")
os._exit(0)
