"""Вікно «Налаштування…» (Меню ▾ / Ctrl+,): налаштування програми й сервісні дії.

Ліворуч — список розділів, праворуч — сторінка розділу. Кнопки: OK (зберегти й закрити), Скасувати,
Застосувати (зберегти й застосувати, не закриваючи). Збережене одразу передається головному вікну
сигналом `applied` → MainWindow.apply_settings. Дії (очистити кеш, перевірити оновлення, журнали)
виконуються одразу, незалежно від OK/Скасувати.
"""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QListWidget, QPushButton, QRadioButton, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)
from core.settings import AUTOSAVE_CHOICES, TAIL_GUARD_MAX, load_settings, save_settings

_LAUNCH = (("compact", "Компактний"), ("normal", "Звичайний"),
           ("last", "Як під час останнього закриття"))
_AUTOSAVE_TEXT = {0: "Вимкнено", 30: "Кожні 30 с", 60: "Щохвилини", 120: "Кожні 2 хв", 300: "Кожні 5 хв"}
_FOLDER_QSS = "background:#181520; border:1px solid #2a2433; border-radius:8px; padding:6px 9px;"
_RADIO_QSS = ("QRadioButton { spacing:7px; background:transparent; padding:2px 0; }"
              "QRadioButton::indicator { width:14px; height:14px; border:1px solid #3e364d; border-radius:8px;"
              " background:#181520; }"
              "QRadioButton::indicator:hover { border-color:#ff2e63; }"
              "QRadioButton::indicator:checked { border-color:#ff2e63; background:qradialgradient(cx:0.5, cy:0.5,"
              " radius:0.5, fx:0.5, fy:0.5, stop:0 #ff2e63, stop:0.5 #ff2e63, stop:0.6 #181520, stop:1 #181520); }")
SECTIONS = ("Загальне", "Експорт", "Плашки", "Сховище", "Про програму")


def fmt_size(n: int) -> str:
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} КБ"
    if n < 1024 ** 3:
        return f"{n / 1024 ** 2:.1f} МБ"
    return f"{n / 1024 ** 3:.2f} ГБ"


class SettingsDialog(QDialog):
    """win — головне вікно: сервісні кнопки викликають його наявні дії (оновлення, звіт, журнали)."""

    applied = Signal(dict)

    def __init__(self, win, settings_file=None, cache_dir=None):
        super().__init__(win)
        self.win = win
        self._file = settings_file
        self._cache_dir = cache_dir
        self.settings = load_settings(settings_file)
        self._folder = ""
        self.setWindowTitle("Налаштування")
        self.setFixedSize(780, 520)
        self.setStyleSheet(_RADIO_QSS)

        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        side = QFrame(); side.setObjectName("settings_side"); side.setFixedWidth(200)
        side.setStyleSheet("QFrame#settings_side { background:#100f15; border-right:1px solid #1f1c27; }")
        sl = QVBoxLayout(side); sl.setContentsMargins(14, 18, 14, 14); sl.setSpacing(12)
        h1 = QLabel("Налаштування"); h1.setStyleSheet("font-size:18px; font-weight:800; background:transparent;")
        sl.addWidget(h1)
        self.nav = QListWidget(); self.nav.setObjectName("settings_nav")
        self.nav.setStyleSheet("QListWidget#settings_nav { background:transparent; border:0; padding:0; }")
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.addItems(list(SECTIONS))
        sl.addWidget(self.nav, 1)
        ver = QLabel(f"BANNER LAB {self._version()}"); ver.setObjectName("dim"); sl.addWidget(ver)
        root.addWidget(side)

        right = QVBoxLayout(); right.setContentsMargins(26, 20, 22, 16); right.setSpacing(12)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        for build in (self._page_general, self._page_export, self._page_banners, self._page_storage, self._page_about):
            self.stack.addWidget(build())
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        bot = QHBoxLayout(); bot.setSpacing(6); bot.addStretch(1)
        self.b_cancel = QPushButton("Скасувати"); self.b_cancel.clicked.connect(self.reject)
        self.b_apply = QPushButton("Застосувати"); self.b_apply.clicked.connect(self._apply)
        self.b_ok = QPushButton("OK"); self.b_ok.setObjectName("primary"); self.b_ok.clicked.connect(self._ok)
        self.b_ok.setDefault(True); self.b_ok.setMinimumWidth(90)
        for b in (self.b_cancel, self.b_apply, self.b_ok):
            bot.addWidget(b)
        right.addLayout(bot)
        root.addLayout(right, 1)
        self._load_values()
        self.b_apply.setEnabled(False)
        self.nav.setFocus()

    # ---------- побудова сторінок ----------
    @staticmethod
    def _version() -> str:
        try:
            from core.updater import APP_VERSION
            return str(APP_VERSION)
        except Exception:
            return ""

    def _page(self, title: str, sub: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(4)
        t = QLabel(title); t.setStyleSheet("font-size:18px; font-weight:800;")
        s = QLabel(sub); s.setObjectName("dim"); s.setWordWrap(True)
        v.addWidget(t); v.addWidget(s); v.addSpacing(10)
        return w, v

    @staticmethod
    def _option(v: QVBoxLayout, title: str | None, control, hint: str) -> None:
        """Один пункт: заголовок, елемент керування і коротке сіре пояснення під ним."""
        box = QVBoxLayout(); box.setSpacing(5); box.setContentsMargins(0, 0, 0, 14)
        if title:
            t = QLabel(title); t.setStyleSheet("font-weight:700;"); box.addWidget(t)
        if isinstance(control, QWidget):
            box.addWidget(control)
        else:
            box.addLayout(control)
        h = QLabel(hint); h.setObjectName("dim"); h.setWordWrap(True); box.addWidget(h)
        v.addLayout(box)

    def _changed(self, *_):
        if not hasattr(self, "b_apply"):           # ще будується
            return
        self.b_apply.setEnabled(self.collect() != self.settings)

    def _page_general(self) -> QWidget:
        w, v = self._page("Загальне", "Запуск програми, оновлення й автозбереження.")
        rows = QVBoxLayout(); rows.setSpacing(4)
        self.launch_group = QButtonGroup(self)
        self.launch_radios: dict[str, QRadioButton] = {}
        for key, text in _LAUNCH:
            rb = QRadioButton(text); self.launch_group.addButton(rb); self.launch_radios[key] = rb; rows.addWidget(rb)
            rb.toggled.connect(self._changed)
        self._option(v, "Режим вікна під час запуску", rows,
                     "Діє з наступного запуску. Перемкнути зараз — Ctrl+M.")
        self.k_update = QCheckBox("Перевіряти оновлення автоматично")
        self.k_update.toggled.connect(self._changed)
        self._option(v, None, self.k_update,
                     "Під час запуску і раз на 6 годин. Якщо вийшла нова версія, у шапці з'явиться кнопка «Оновити».")
        self.k_fast = QCheckBox("Швидке прев'ю важких відео")
        self.k_fast.toggled.connect(self._changed)
        self._option(v, None, self.k_fast,
                     "Для відео вище 1080p або з високим бітрейтом у фоні робиться легка копія — прев'ю не гальмує. "
                     "Експорт завжди з оригіналу.")
        self.c_autosave = QComboBox()
        for sec in AUTOSAVE_CHOICES:
            self.c_autosave.addItem(_AUTOSAVE_TEXT[sec], sec)
        self.c_autosave.setFixedWidth(180)
        self.c_autosave.currentIndexChanged.connect(self._changed)
        self._option(v, "Автозбереження", self.c_autosave,
                     "Копія незбереженого проєкту для відновлення після збою. Сам файл проєкту не перезаписується.")
        v.addStretch(1)
        return w

    def _page_export(self) -> QWidget:
        w, v = self._page("Експорт", "Куди і як зберігати готові відео.")
        row = QHBoxLayout(); row.setSpacing(6)
        self.lbl_folder = QLabel(); self.lbl_folder.setMinimumWidth(260)
        self.b_folder = QPushButton("Вибрати…"); self.b_folder.clicked.connect(self._pick_folder)
        self.b_folder_reset = QPushButton("Скинути"); self.b_folder_reset.setObjectName("ghost")
        self.b_folder_reset.clicked.connect(lambda: self._set_folder(""))
        row.addWidget(self.lbl_folder, 1); row.addWidget(self.b_folder); row.addWidget(self.b_folder_reset)
        self._option(v, "Папка для готових відео", row,
                     "Відкривається першою в діалозі експорту. Не задано — остання папка, куди ви експортували.")
        self.k_hw = QCheckBox("Апаратне прискорення (GPU)")
        self.k_hw.toggled.connect(self._changed)
        self._option(v, None, self.k_hw,
                     "Декодування відеокартою і GPU-кодер (NVENC / QuickSync / AMF). Вимкніть, якщо експорт падає "
                     "або дає артефакти: тоді працюють лише процесор і libx264 — повільніше, але надійно.")
        self.c_par = QComboBox(); self.c_par.setFixedWidth(180)
        from core import exporter
        auto_t = "Авто"
        if exporter.detect_best_encoder.cache_info().currsize:   # кодер уже визначено — без пробних запусків
            from core.batch import auto_workers
            auto_t = f"Авто ({auto_workers()})"
        self.c_par.addItem(auto_t, 0)
        for n in range(1, 5):
            self.c_par.addItem(str(n), n)
        self.c_par.currentIndexChanged.connect(self._changed)
        self._option(v, "Паралельно", self.c_par,
                     "Скільки відео експортувати одночасно. «Авто» — за відеокартою: NVENC — 2–4, "
                     "QuickSync / AMF — 2, процесор — 1. Більше — швидше пачка, але вище навантаження.")
        self.k_warn = QCheckBox("Попереджати про відео без плашки")
        self.k_warn.toggled.connect(self._changed)
        self._option(v, None, self.k_warn,
                     "Після кнопки «Експорт» показати список відео, які будуть експортовані без жодної плашки.")
        v.addStretch(1)
        return w

    def _page_banners(self) -> QWidget:
        w, v = self._page("Плашки", "Правила розміщення плашок на відео.")
        row = QHBoxLayout(); row.setSpacing(8)
        self.s_tail = QSpinBox(); self.s_tail.setRange(0, TAIL_GUARD_MAX); self.s_tail.setSingleStep(1)
        self.s_tail.setSuffix(" с"); self.s_tail.setFixedWidth(90)
        self.s_tail.valueChanged.connect(self._changed)
        row.addWidget(self.s_tail); row.addStretch(1)
        self._option(v, "Без Pause в останні секунди відео", row,
                     "Плашка Pause зупиняє відео, тож у самому кінці вона зайва. Діє для автозаповнення, "
                     "ручного додавання, пачки й експорту. Overlay ставиться будь-де, якщо доіграє до кінця. "
                     "0 — без обмеження. Типово 15 с.")
        self.k_auto_banner = QCheckBox("Автоматично накладати останню плашку")
        self.k_auto_banner.toggled.connect(self._changed)
        self._option(v, None, self.k_auto_banner,
                     "Нові відео одразу отримують плашку, яку ви ставили останньою, з її налаштуваннями "
                     "«Додати на відео». Ctrl+Z — прибрати. Інша картка (подвійний клік) замінює її.")
        v.addStretch(1)
        return w

    def _page_storage(self) -> QWidget:
        w, v = self._page("Сховище", "Тимчасові файли програми і журнали.")
        row = QHBoxLayout(); row.setSpacing(8)
        self.lbl_cache = QLabel("…"); self.lbl_cache.setStyleSheet("font-size:15px; font-weight:700;")
        self.b_cache = QPushButton("Очистити кеш прев'ю"); self.b_cache.clicked.connect(self._clear_cache)
        row.addWidget(self.lbl_cache); row.addStretch(1); row.addWidget(self.b_cache)
        self._option(v, "Кеш прев'ю", row,
                     "Готові кадри плашок із прибраним зеленим фоном, щоб прев'ю відкривалось миттєво. "
                     "Після очищення кадри перебудуються під час наступного перегляду. Обмеження — 2 ГБ.")
        self.b_logs = QPushButton("Відкрити папку журналів"); self.b_logs.clicked.connect(self.win.open_log_folder)
        logs_row = QHBoxLayout(); logs_row.addWidget(self.b_logs); logs_row.addStretch(1)
        self._option(v, "Журнали", logs_row, "Файли bannerlab.log — знадобляться, якщо щось пішло не так.")
        v.addStretch(1)
        self.refresh_cache_size()
        return w

    def _page_about(self) -> QWidget:
        w, v = self._page("Про програму", "Версія, оновлення і зворотний зв'язок.")
        ver = QLabel(f"BANNER LAB  {self._version()}"); ver.setStyleSheet("font-size:15px; font-weight:700;")
        self._option(v, None, ver, "Вставка відеоплашок із зеленим фоном у вертикальні ролики (Pause / Overlay).")
        self.b_update = QPushButton("Перевірити оновлення"); self.b_update.clicked.connect(self.win.open_updater)
        r1 = QHBoxLayout(); r1.addWidget(self.b_update); r1.addStretch(1)
        self._option(v, None, r1, "Відкриває вікно оновлення: нова версія завантажується і встановлюється звідти.")
        self.b_report = QPushButton("Звіт про помилку"); self.b_report.clicked.connect(self.win.save_error_report)
        r2 = QHBoxLayout(); r2.addWidget(self.b_report); r2.addStretch(1)
        self._option(v, None, r2, "Зберігає zip із журналами на Робочий стіл — надішліть його розробнику.")
        v.addStretch(1)
        return w

    # ---------- значення ----------
    def _load_values(self):
        s = self.settings
        self.launch_radios.get(s.get("launch_mode", "last"), self.launch_radios["last"]).setChecked(True)
        self.k_update.setChecked(bool(s.get("auto_update_check", True)))
        i = self.c_autosave.findData(int(s.get("autosave_s", 60)))
        self.c_autosave.setCurrentIndex(max(0, i))
        self._set_folder(s.get("export_folder", ""))
        self.k_hw.setChecked(bool(s.get("hw_accel", True)))
        self.k_warn.setChecked(bool(s.get("warn_no_banner", True)))
        self.s_tail.setValue(int(s.get("tail_guard_s", 15)))
        self.k_auto_banner.setChecked(bool(s.get("auto_banner", True)))
        self.k_fast.setChecked(bool(s.get("fast_preview", True)))
        self.c_par.setCurrentIndex(max(0, self.c_par.findData(int(s.get("export_parallel", 0) or 0))))

    def launch_mode(self) -> str:
        return next((k for k, rb in self.launch_radios.items() if rb.isChecked()), "last")

    def collect(self) -> dict:
        out = dict(self.settings)
        out.update(launch_mode=self.launch_mode(), auto_update_check=self.k_update.isChecked(),
                   autosave_s=int(self.c_autosave.currentData()), export_folder=self._folder,
                   hw_accel=self.k_hw.isChecked(), warn_no_banner=self.k_warn.isChecked(),
                   tail_guard_s=self.s_tail.value(), auto_banner=self.k_auto_banner.isChecked(),
                   fast_preview=self.k_fast.isChecked(), export_parallel=int(self.c_par.currentData()))
        return out

    def _set_folder(self, path: str):
        self._folder = path or ""
        self.lbl_folder.setText(self._folder or "Не задано — остання використана")
        self.lbl_folder.setToolTip(self._folder)
        self.lbl_folder.setStyleSheet(_FOLDER_QSS + ("" if self._folder else " color:#8b8798;"))
        self.b_folder_reset.setEnabled(bool(self._folder))
        self._changed()

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Папка для готових відео", self._folder or "")
        if d:
            self._set_folder(os.path.normpath(d))

    # ---------- кеш ----------
    def refresh_cache_size(self):
        from core.keycache import disk_cache_size
        try:
            n = disk_cache_size(self._cache_dir)
        except OSError:
            n = 0
        self.lbl_cache.setText(f"Зараз займає {fmt_size(n)}")
        self.b_cache.setEnabled(n > 0)

    def _clear_cache(self):
        from core.keycache import clear_disk_cache
        from .notify import ask_confirm
        if not ask_confirm(self, "Очистити кеш прев'ю?",
                           "Кадри плашок буде видалено з диска. Проєкти й бібліотека не зміняться; "
                           "прев'ю перебудує кадри, коли знадобляться."):
            return
        freed, skipped = clear_disk_cache(self._cache_dir)
        self.refresh_cache_size()
        msg = f"Звільнено {fmt_size(freed)}"
        if skipped:
            msg += f" · {skipped} файл(ів) зараз відкриті в прев'ю й лишились"
        self.lbl_cache.setToolTip(msg)
        if hasattr(self.win, "statusBar"):
            self.win.statusBar().showMessage(msg, 5000)

    # ---------- кнопки ----------
    def _apply(self):
        self.settings = self.collect()
        save_settings(self.settings, self._file)
        self.applied.emit(dict(self.settings))
        self.b_apply.setEnabled(False)

    def _ok(self):
        if self.collect() != self.settings:
            self._apply()
        self.accept()

    def keyPressEvent(self, e):
        # Ctrl+PgUp/PgDn — між розділами (як вкладки)
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier and e.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            step = -1 if e.key() == Qt.Key.Key_PageUp else 1
            self.nav.setCurrentRow((self.nav.currentRow() + step) % self.nav.count())
            return
        super().keyPressEvent(e)
