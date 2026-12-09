"""Дизайн-токени та стилі BANNER LAB (редизайн 1.2; «Тихий режим» — блок наприкінці). Кольори — з docs/design/*.dc.html."""

BG = "#0c0b10"; PANEL = "#100f15"; CARD = "#17151e"; LINE = "#1f1c27"; BORDER = "#262230"
TEXT = "#eeecf3"; TEXT2 = "#b9b4c6"; MUTED = "#8a8597"; DIM = "#6f6a7c"
ACCENT = "#ff3d6e"; OVERLAY = "#3d8fd1"; OK = "#19c37d"; ERR = "#f87171"

QSS = """
* { font-family: 'Segoe UI Variable Text', 'Segoe UI', 'Rubik', sans-serif; font-size: 13px; font-weight: 500; outline: 0; }
QMainWindow, QDialog { background:#0c0b10; color:#f4f3f8; }
QWidget { background:transparent; color:#f4f3f8; }
QStatusBar { background:#0c0b10; color:#8b8798; border-top:1px solid #1e1b26; font-size:12px; }
QStatusBar::item { border:0; }
QToolTip { background:#1a1722; color:#ffffff; border:1px solid #352c42; padding:6px 8px; border-radius:8px; }

QLabel#logo {
    font-size:18px; font-weight:900; color:#ffffff; letter-spacing:1.6px;
    background:transparent; padding:2px 6px;
}
QLabel#h { color:#8b8798; font-size:11px; font-weight:700; letter-spacing:0.9px; background:transparent; }
QLabel#dim { color:#8b8798; background:transparent; font-size:12px; }
QLabel#title { font-size:13px; font-weight:700; color:#ffffff; background:transparent; }
QLabel { background:transparent; }

QFrame#pillbar { background:#100f15; border:1px solid #1f1c27; border-radius:12px; }
QFrame#card { background:#100f15; border:1px solid #1f1c27; border-radius:16px; }
QFrame#phone_frame {
    background:#08070a; border:2px solid rgba(255,61,110,0.55); border-radius:16px;
}

QPushButton, QToolButton {
    background:#1b1824; border:1px solid #2d2738; border-radius:9px;
    padding:6px 12px; color:#f0eef6; font-weight:600;
}
QPushButton:hover, QToolButton:hover { background:#242030; border-color:#423852; }
QPushButton:pressed { background:#15131c; }
QPushButton#small { padding:4px 10px; border-radius:7px; font-weight:600; color:#d6d3e0; }
QPushButton:disabled, QToolButton:disabled { color:#544f63; background:#14121a; border-color:#1f1b28; }

QPushButton#ghost { background:transparent; border:1px solid transparent; color:#b8b3c7; padding:5px 9px; border-radius:8px; }
QPushButton#ghost:hover { background:#1e1a28; border-color:#2e283b; color:#ffffff; }
QPushButton#ghost:checked { background:rgba(255,61,110,0.16); color:#ff4d79; font-weight:700; border-color:rgba(255,61,110,0.5); }
QPushButton#ghost:disabled { background:transparent; border-color:transparent; color:#4a4558; }

QPushButton#primary {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ff3d6e,stop:1 #d91b4c);
    color:#ffffff; font-weight:800; font-size:13px; border:0; border-radius:10px; padding:8px 16px;
}
QPushButton#primary:hover { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ff4777,stop:1 #f02459); }

QPushButton#accent_soft {
    background:rgba(255,61,110,0.14); border:1px solid rgba(255,61,110,0.48);
    color:#ff5c85; font-weight:700; border-radius:9px; padding:6px 12px;
}
QPushButton#accent_soft:hover { background:rgba(255,61,110,0.25); color:#ffffff; }

QPushButton#danger_soft {
    background:rgba(239,68,68,0.12); border:1px solid rgba(239,68,68,0.35);
    color:#f87171; font-weight:600; border-radius:8px; padding:4px 9px;
}
QPushButton#danger_soft:hover { background:rgba(239,68,68,0.24); }
QPushButton#danger_soft_sm {
    background:transparent; border:1px solid rgba(239,68,68,0.28);
    color:#f87171; font-size:11px; border-radius:7px; padding:2px 8px;
}
QPushButton#danger_soft_sm:hover { background:rgba(239,68,68,0.16); }

QPushButton#seg_l, QPushButton#seg_r { background:#17141f; border:1px solid #2d2738; padding:5px 10px; font-weight:600; }
QPushButton#seg_l { border-top-right-radius:0; border-bottom-right-radius:0; }
QPushButton#seg_r { border-top-left-radius:0; border-bottom-left-radius:0; border-left:0; }
QPushButton#seg_l:checked, QPushButton#seg_r:checked { background:#ff3d6e; color:#ffffff; border-color:#ff3d6e; }

QPushButton#play { border-radius:16px; background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ff3b6b,stop:1 #e11d48); color:#ffffff; padding:0; border:0; }
QPushButton#play:hover { background:#ff4777; }
QPushButton#pos_btn { background:#1a1722; border:1px solid #2d2738; border-radius:7px; padding:3px; font-size:12px; min-width:26px; min-height:24px; }
QPushButton#pos_btn:hover { border-color:#ff3d6e; color:#ff4d79; }
QToolButton:checked { background:#ff3d6e; color:#ffffff; border-color:#ff3d6e; }

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox {
    background:#181520; border:1px solid #2d2738; border-radius:8px; padding:5px 8px;
    selection-background-color:#ff3d6e; selection-color:#ffffff;
}
QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus { border-color:#ff3d6e; }
QLineEdit#time { font-family:'Cascadia Mono','Consolas'; font-size:12px; font-weight:700; color:#ff5c85; text-align:center; }
QComboBox { combobox-popup: 0; }
QComboBox::drop-down { border:0; width:20px; }
QComboBox QAbstractItemView { background:#181520; border:1px solid #352c42; padding:4px; selection-background-color:#ff3d6e; selection-color:#ffffff; }
QComboBox QAbstractItemView::item { min-height:26px; padding:4px 8px; }
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width:0; border:0; }

QListWidget { background:#0f0d14; border:1px solid #231e2c; border-radius:10px; padding:4px; }
QListWidget::item { padding:7px 9px; border-radius:8px; margin:1px 0; }
QListWidget::item:hover { background:#1c1826; }
QListWidget::item:selected { background:rgba(255,61,110,0.18); color:#ff5c85; border:1px solid rgba(255,61,110,0.5); font-weight:700; }

QTabWidget { background:transparent; border:0; }
QTabWidget::pane { border:0; background:#100f15; padding-top:10px; }
QTabWidget::pane > QWidget { background:#100f15; }
QTabBar { background:transparent; border:0; }
QTabBar::tab { background:#1a1723; color:#9c97aa; border:1px solid #2a2436; padding:7px 14px; border-radius:9px; margin-right:6px; font-weight:600; }
QTabBar::tab:selected { background:#ff3d6e; color:#ffffff; font-weight:700; border-color:#ff3d6e; }

QSlider::groove:horizontal { height:4px; background:#2b2536; border-radius:2px; border:0; }
QSlider::sub-page:horizontal { background:#ff3d6e; border-radius:2px; border:0; }
QSlider::handle:horizontal { background:#ffffff; border:2px solid #ff3d6e; width:10px; height:10px; margin:-5px 0; border-radius:7px; }
QSlider::handle:horizontal:hover { background:#ff3d6e; border:2px solid #ffffff; }

QCheckBox { spacing:7px; background:transparent; }
QCheckBox::indicator { width:16px; height:16px; border:1px solid #3e364d; border-radius:5px; background:#181520; }
QCheckBox::indicator:checked { background:#ff3d6e; border-color:#ff3d6e; }

QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:0; }
QScrollBar:vertical { background:transparent; width:7px; }
QScrollBar::handle:vertical { background:#2b2536; border-radius:4px; min-height:28px; }
QScrollBar:horizontal { background:transparent; height:7px; }
QScrollBar::handle:horizontal { background:#2b2536; border-radius:4px; min-width:28px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::handle:hover { background:#453b57; }

QMenu { background:#181520; border:1px solid #352c42; border-radius:10px; padding:5px; }
QMenu::item { padding:7px 18px; border-radius:6px; }
QMenu::item:selected { background:#ff3d6e; color:#ffffff; }
QDialog, QProgressDialog, QMessageBox { background:#100f15; }
QProgressBar { background:#1b1824; border:0; border-radius:6px; text-align:center; height:12px; }
QProgressBar::chunk { background:#ff3d6e; border-radius:6px; }


/* --- редизайн 1.2 --- */
QFrame#card { background:#100f15; border:1px solid #1f1c27; border-radius:14px; }
QLabel#projname { color:#b9b4c6; font-size:13px; }
QLabel#saved { color:#6f6a7c; font-size:12px; }
QListWidget#library { background:transparent; border:0; padding:0; }
QListWidget#library::item { background:#17151e; border:1px solid #262230; border-radius:10px; margin:3px; padding:4px; color:#eeecf3; }
QListWidget#library::item:selected { background:#1d1a26; border:1px solid #ff3d6e; color:#ffffff; }
QListWidget#library::item:hover { border-color:#3a2f45; }
QListWidget#queue { background:transparent; border:0; padding:0; }
QListWidget#queue::item { border-radius:8px; padding:4px; margin:1px 0; }
QListWidget#queue::item:selected { background:#1d1a26; border:1px solid #3a2f45; color:#ffffff; }
QTabWidget#inspector::pane { border:0; background:transparent; padding-top:8px; }
QTabWidget#inspector > QTabBar::tab { background:transparent; color:#8a8597; border:0; padding:6px 14px; margin-right:2px; border-radius:7px; }
QTabWidget#inspector > QTabBar::tab:selected { background:#2a2535; color:#ffffff; font-weight:700; }
QTabWidget#inspector > QTabBar { background:#17151e; border-radius:9px; }

/* --- редизайн 1.4 (ближче до макетів) --- */
* { font-family: 'Segoe UI Variable Text', 'Segoe UI', 'Rubik', sans-serif; }
QLabel#logo { font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-weight:800; letter-spacing:1.5px; }
QFrame#stage { background:transparent; border:0; }
QPushButton#play { background:#ffffff; border:0; border-radius:19px; padding:0; }
QPushButton#play:hover { background:#e9e6f0; }
QPushButton#tool { background:transparent; border:1px solid #262230; color:#b9b4c6; border-radius:7px; padding:4px 10px; font-size:12px; min-height:22px; }
QPushButton#tool:hover { border-color:#3a2f45; color:#ffffff; }
QPushButton#tool:checked { background:rgba(255,61,110,0.12); border-color:#3a2f45; color:#ff7a9b; }
QToolButton#fs_corner { background:transparent; border:1px solid #262230; border-radius:7px; }
QToolButton#fs_corner:hover { border-color:#3a2f45; }
QToolButton#fs_corner:pressed, QToolButton#fs_corner:checked { background:rgba(255,61,110,0.12); border-color:#3a2f45; }
QLabel#badge { background:rgba(0,0,0,0.62); color:#ffffff; border-radius:6px; padding:3px 8px; font-size:11px; font-weight:700; }
QPushButton#segbig { background:transparent; border:1px solid #262230; color:#b9b4c6; border-radius:8px; padding:7px 10px; font-weight:600; }
QPushButton#segbig:checked { background:rgba(255,61,110,0.12); border-color:#ff3d6e; color:#ffffff; }
QPushButton#chip { background:transparent; border:1px solid #262230; color:#b9b4c6; border-radius:13px; padding:4px 10px; font-size:12px; }
QPushButton#chip:checked { background:rgba(255,61,110,0.12); border-color:#ff3d6e; color:#ffffff; }
QPushButton#cell { background:#1c1924; border:0; border-radius:3px; padding:0; min-width:0; }
QPushButton#cell:hover { background:#2a2535; }
QPushButton#cell:checked { background:#ff3d6e; }
QPushButton#plus { background:#1c1924; border:0; border-radius:6px; padding:0; color:#d8d4e2; font-weight:700; }
QPushButton#plus:hover { background:#2a2535; color:#ffffff; }
QDoubleSpinBox#timecode, QLineEdit#time { font-family:'Cascadia Mono','Consolas',monospace; font-size:12px; color:#ffffff; }
QLineEdit#time { background:transparent; border:0; }

/* --- «Тихий режим»: один акцент лише для головної дії й вибору, мінімум рамок, радіус 8 --- */
* { font-family: 'Inter', 'Segoe UI Variable Text', 'Segoe UI', sans-serif; }
QMainWindow, QWidget#root { background:#0c0b10; }
QStatusBar { border-top:0; color:#6f6a7c; }
QLabel#head { font-size:14px; font-weight:600; color:#eeecf3; padding-left:2px; }
QLabel#insp_title { font-size:14px; font-weight:700; color:#ffffff; }
QFrame#card { background:#121118; border:0; border-radius:8px; }
QFrame#side { background:transparent; border:0; }
QFrame#apply_card { background:#17151e; border:0; border-radius:8px; }
QPushButton, QToolButton { border-radius:8px; }
QPushButton#primary { border-radius:8px; background:#ff3d6e; padding:7px 16px; }
QPushButton#primary:hover { background:#ff5580; }
QPushButton#primary:disabled { background:#3a2430; color:#8a6f7a; }
QPushButton#ghost { border-radius:8px; }
QPushButton#tool { border:0; background:transparent; color:#b9b4c6; border-radius:8px; }
QPushButton#tool:hover { background:#1c1a24; color:#ffffff; }
QPushButton#tool:checked { background:rgba(255,61,110,0.14); color:#ff7a9b; }
QPushButton#link { background:transparent; border:0; color:#b9b4c6; padding:4px 0; font-weight:600; text-align:left; }
QPushButton#link:hover { color:#ffffff; }
QPushButton#dashed { background:transparent; border:1px dashed #34303f; color:#8a8597; border-radius:8px; padding:8px; }
QPushButton#dashed:hover { border-color:#ff3d6e; color:#ffffff; }
QWidget#seg2 { background:#15131b; border-radius:8px; }
QPushButton#seg2btn { background:transparent; border:0; color:#8a8597; padding:6px 4px; border-radius:6px; font-weight:600; }
QPushButton#seg2btn:hover { color:#ffffff; }
QPushButton#seg2btn:checked { background:#24212d; color:#ffffff; }
QListWidget#library { background:transparent; border:0; padding:0; }
QListWidget#library::item { background:transparent; border:2px solid transparent; border-radius:8px; margin:1px; padding:2px; color:#b9b4c6; }
QListWidget#library::item:hover { background:#15131b; }
QListWidget#library::item:selected { background:transparent; border:2px solid #ff3d6e; color:#ffffff; }
QListWidget#queue { background:transparent; border:0; padding:0; }
QListWidget#queue::item { border:0; border-radius:8px; padding:4px; margin:1px 0; color:#b9b4c6; }
QListWidget#queue::item:hover { background:#15131b; }
QListWidget#queue::item:selected { background:#1d1a26; border:0; color:#ffffff; }
QToolButton#card_btn { background:transparent; border:2px solid transparent; border-radius:8px; padding:4px; color:#b9b4c6; }
QToolButton#card_btn:hover { background:#15131b; }
QToolButton#card_btn:checked { background:transparent; border-color:#ff3d6e; color:#ffffff; }
QToolButton#card_add { background:transparent; border:1px dashed #34303f; border-radius:8px; color:#8a8597; font-size:22px; }
QToolButton#card_add:hover { border-color:#ff3d6e; color:#ffffff; }
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox { border-radius:8px; }
QPushButton#segbig { border-radius:8px; }
QPushButton#segbig:checked { background:rgba(255,61,110,0.12); border-color:#ff3d6e; }
QTabWidget#inspector > QTabBar { border-radius:8px; }
QMenu { border-radius:8px; }
QLabel#time_total { color:#a6a1b3; background:transparent; font-size:12px; }
/* --- згорнута ліва колонка (Ctrl+B) --- */
QListWidget#rail { background:transparent; border:0; padding:0; }
QListWidget#rail::item { border:2px solid transparent; border-radius:9px; padding:2px; margin:1px 4px; }
QListWidget#rail::item:selected { border:2px solid #ff3d6e; background:#1d1a26; }
QListWidget#rail::item:hover { border-color:#3a2f45; }
QToolButton#rail_btn { padding:0; background:transparent; border:1px solid #262230; border-radius:7px; color:#b9b4c6; font-size:15px; }
QToolButton#rail_btn:hover { border-color:#3a2f45; color:#ffffff; }
QToolButton#rail_badge { padding:0; background:#17151e; border:0; border-radius:8px; color:#b9b4c6; font-size:11px; }
QToolButton#rail_badge:hover { color:#ffffff; }
"""
