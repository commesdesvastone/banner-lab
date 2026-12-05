"""Сповіщення, підтвердження і звук завершення."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QPushButton, QVBoxLayout,
                               QLabel)


def play_done_chime():
    """М'який приємний акорд завершення експорту (без системного звуку Windows)."""
    import io
    import math
    import struct
    import sys
    import wave
    if sys.platform != "win32":
        return
    try:
        import winsound
        sr = 22050
        notes = [(523.25, 0.00, 0.16), (659.25, 0.08, 0.18), (783.99, 0.16, 0.28)]  # C5 - E5 - G5
        dur = 0.48
        n = int(sr * dur)
        samples = [0.0] * n
        for freq, start_t, length in notes:
            i0 = int(start_t * sr)
            m = int(length * sr)
            for j in range(m):
                if i0 + j >= n: break
                t = j / sr
                env = min(1.0, t / 0.012) * math.exp(-t * 9.5)
                samples[i0 + j] += 0.18 * env * (math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(4 * math.pi * freq * t))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
            pcm = b"".join(struct.pack("<h", max(-32767, min(32767, int(s * 32767)))) for s in samples)
            wf.writeframes(pcm)
        winsound.PlaySound(buf.getvalue(), winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass


class NotifyDialog(QDialog):
    """Сучасне темне сповіщення у стилі BANNER LAB без системних іконок і звуків Windows."""
    def __init__(self, parent, title: str, text: str, kind: str = "info"):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(360)

        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QFrame
        frame = QFrame(); frame.setStyleSheet(
            "QFrame { background:#15131c; border:1px solid #352c44; border-radius:14px; }"
        )
        fl = QVBoxLayout(frame); fl.setContentsMargins(18, 16, 18, 16); fl.setSpacing(12)

        top = QHBoxLayout(); top.setSpacing(10)
        colors = {"success": ("✓", "#22c55e"), "error": ("✕", "#ef4444"), "warn": ("!", "#f59e0b"), "info": ("✦", "#ff2e63")}
        sym, col = colors.get(kind, colors["info"])
        badge = QLabel(sym); badge.setFixedSize(30, 30); badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(f"background:{col}; color:#ffffff; font-weight:800; font-size:15px; border-radius:15px; border:0;")
        t_lbl = QLabel(title); t_lbl.setStyleSheet("font-size:14px; font-weight:800; color:#ffffff; border:0;")
        b_x = QPushButton("✕"); b_x.setObjectName("ghost"); b_x.setFixedSize(26, 26); b_x.clicked.connect(self.accept)
        top.addWidget(badge); top.addWidget(t_lbl, 1); top.addWidget(b_x)
        fl.addLayout(top)

        msg = QLabel(text); msg.setWordWrap(True); msg.setStyleSheet("color:#d6d3e0; font-size:13px; border:0;")
        fl.addWidget(msg)

        bot = QHBoxLayout(); bot.addStretch(1)
        ok = QPushButton("Зрозуміло"); ok.setObjectName("primary"); ok.setMinimumWidth(110); ok.clicked.connect(self.accept)
        bot.addWidget(ok)
        fl.addLayout(bot)
        outer.addWidget(frame)


def show_notice(parent, title: str, text: str, kind: str = "info"):
    NotifyDialog(parent, title, text, kind).exec()


def ask_confirm(parent, title: str, text: str) -> bool:
    from PySide6.QtWidgets import QFrame
    dlg = QDialog(parent)
    dlg.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
    dlg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    dlg.setMinimumWidth(360)
    outer = QVBoxLayout(dlg); outer.setContentsMargins(0, 0, 0, 0)
    frame = QFrame(); frame.setStyleSheet("QFrame { background:#15131c; border:1px solid #352c44; border-radius:14px; }")
    fl = QVBoxLayout(frame); fl.setContentsMargins(18, 16, 18, 16); fl.setSpacing(12)
    t_lbl = QLabel(title); t_lbl.setStyleSheet("font-size:14px; font-weight:800; color:#ffffff; border:0;")
    fl.addWidget(t_lbl)
    msg = QLabel(text); msg.setWordWrap(True); msg.setStyleSheet("color:#d6d3e0; font-size:13px; border:0;")
    fl.addWidget(msg)
    bot = QHBoxLayout(); bot.addStretch(1)
    b_no = QPushButton("Ні"); b_no.clicked.connect(dlg.reject)
    b_yes = QPushButton("Так"); b_yes.setObjectName("primary"); b_yes.clicked.connect(dlg.accept)
    bot.addWidget(b_no); bot.addWidget(b_yes)
    fl.addLayout(bot); outer.addWidget(frame)
    return dlg.exec() == QDialog.DialogCode.Accepted


def confirm_no_banner_export(parent, names: list[str]) -> bool:
    """Після кнопки «Експорт»: список відео, які підуть без плашки (прокрутка, якщо їх багато).
    True — «Експортувати», False — «Скасувати»."""
    from PySide6.QtWidgets import QFrame, QListWidget
    dlg = QDialog(parent); dlg.setObjectName("no_banner_confirm")
    dlg.setWindowTitle("Експорт без плашки")
    dlg.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
    dlg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    dlg.setMinimumWidth(420)
    outer = QVBoxLayout(dlg); outer.setContentsMargins(0, 0, 0, 0)
    frame = QFrame(); frame.setStyleSheet("QFrame { background:#15131c; border:1px solid #352c44; border-radius:14px; }")
    fl = QVBoxLayout(frame); fl.setContentsMargins(18, 16, 18, 16); fl.setSpacing(10)
    top = QHBoxLayout(); top.setSpacing(10)
    badge = QLabel("!"); badge.setFixedSize(30, 30); badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setStyleSheet("background:#f59e0b; color:#ffffff; font-weight:800; font-size:15px; border-radius:15px; border:0;")
    t_lbl = QLabel("Експорт без плашки"); t_lbl.setStyleSheet("font-size:14px; font-weight:800; color:#ffffff; border:0;")
    top.addWidget(badge); top.addWidget(t_lbl, 1); fl.addLayout(top)
    msg = QLabel("Ці відео будуть експортовані без плашки:"); msg.setWordWrap(True)
    msg.setStyleSheet("color:#d6d3e0; font-size:13px; border:0;"); fl.addWidget(msg)
    lst = QListWidget(); lst.setObjectName("no_banner_list"); lst.addItems(names)
    lst.setStyleSheet("QListWidget { background:#0f0d14; border:1px solid #262230; border-radius:8px; color:#ffffff; }")
    lst.setMaximumHeight(min(220, 12 + 24 * len(names))); fl.addWidget(lst)
    bot = QHBoxLayout(); bot.addStretch(1)
    b_no = QPushButton("Скасувати"); b_no.clicked.connect(dlg.reject)
    b_yes = QPushButton("Експортувати"); b_yes.setObjectName("primary"); b_yes.clicked.connect(dlg.accept)
    bot.addWidget(b_no); bot.addWidget(b_yes); fl.addLayout(bot)
    outer.addWidget(frame)
    return dlg.exec() == QDialog.DialogCode.Accepted
