"""Нативні інтеграції Windows (ctypes): DWM, панель завдань, сповіщення."""
import sys
import ctypes
from ctypes import wintypes

_WIN = sys.platform == "win32"


def _build() -> int:
    # Номер збірки Windows
    try:
        return int(sys.getwindowsversion().build)
    except Exception:
        return 0


def _dwm_set(hwnd: int, attr: int, value: int) -> bool:
    # Обгортка DwmSetWindowAttribute для int-значення
    val = ctypes.c_int(value)
    res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(hwnd), ctypes.c_uint(attr),
        ctypes.byref(val), ctypes.sizeof(val))
    return res == 0


def apply_dark_titlebar(widget) -> None:
    """Темний заголовок вікна, Mica та колір caption (де підтримується)."""
    if not _WIN:
        return
    try:
        hwnd = int(widget.winId())
        build = _build()
        # 20 - новий атрибут, 19 - для старих збірок Win10
        if not _dwm_set(hwnd, 20, 1):
            _dwm_set(hwnd, 19, 1)
        if build >= 22621:
            _dwm_set(hwnd, 38, 2)  # DWMWA_SYSTEMBACKDROP_TYPE = Mica
        if build >= 22000:
            _dwm_set(hwnd, 35, 0x00150F10)  # DWMWA_CAPTION_COLOR (BGR #100f15)
    except Exception:
        pass


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(s: str) -> _GUID:
    import uuid
    u = uuid.UUID(s)
    g = _GUID()
    g.Data1, g.Data2, g.Data3 = u.time_low, u.time_mid, u.time_hi_version
    for i, b in enumerate(u.bytes[8:]):
        g.Data4[i] = b
    return g


class TaskbarProgress:
    """Прогрес на іконці панелі завдань (ITaskbarList3).

    Викликати лише з GUI-потоку (COM apartment потоку Qt).
    """

    _NOPROGRESS, _NORMAL, _ERROR = 0, 2, 4

    def __init__(self, widget):
        self._widget = widget
        self._ptr = None      # покажчик на інтерфейс
        self._failed = False

    def _hwnd(self):
        return ctypes.c_void_p(int(self._widget.winId()))

    def _init(self) -> bool:
        # Лінива ініціалізація COM-об'єкта
        if self._ptr:
            return True
        if not _WIN or self._failed:
            return False
        try:
            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)
            clsid = _guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")
            iid = _guid("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEE60}")
            ptr = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(clsid), None, 1, ctypes.byref(iid),
                ctypes.byref(ptr))
            if hr != 0 or not ptr.value:
                self._failed = True
                return False
            self._ptr = ptr
            if self._call(3, ctypes.c_long) != 0:  # HrInit
                self._ptr = None
                self._failed = True
                return False
            return True
        except Exception:
            self._failed = True
            return False

    def _call(self, index, restype, *args):
        # Виклик методу через vtable; args - пари (тип, значення)
        vtbl = ctypes.cast(self._ptr, ctypes.POINTER(
            ctypes.POINTER(ctypes.c_void_p))).contents
        proto = ctypes.WINFUNCTYPE(
            restype, ctypes.c_void_p, *[a[0] for a in args])
        fn = proto(vtbl[index])
        return fn(self._ptr, *[a[1] for a in args])

    def _state(self, flag: int) -> None:
        self._call(10, ctypes.c_long,
                   (ctypes.c_void_p, self._hwnd()), (ctypes.c_int, flag))

    def set(self, fraction: float) -> None:
        try:
            if not self._init():
                return
            f = max(0.0, min(1.0, float(fraction)))
            self._state(self._NORMAL)
            self._call(9, ctypes.c_long,
                       (ctypes.c_void_p, self._hwnd()),
                       (ctypes.c_ulonglong, int(f * 1000)),
                       (ctypes.c_ulonglong, 1000))
        except Exception:
            pass

    def error(self) -> None:
        try:
            if self._init():
                self._state(self._ERROR)
        except Exception:
            pass

    def clear(self) -> None:
        try:
            if self._init():
                self._state(self._NOPROGRESS)
        except Exception:
            pass


_tray = None  # єдиний іконка-трей на модуль


def notify(parent_widget, title: str, text: str) -> None:
    """Системне сповіщення (balloon/toast) через QSystemTrayIcon."""
    global _tray
    if not _WIN:
        return
    try:
        from PySide6.QtWidgets import QApplication, QSystemTrayIcon
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if _tray is None:
            _tray = QSystemTrayIcon(QApplication.windowIcon(), parent_widget)
        _tray.show()
        _tray.showMessage(title, text,
                          QSystemTrayIcon.MessageIcon.Information, 6000)
    except Exception:
        pass


def flash_if_inactive(widget) -> None:
    """Мигання кнопки на панелі завдань, якщо вікно неактивне."""
    try:
        from PySide6.QtWidgets import QApplication
        if not widget.isActiveWindow():
            QApplication.alert(widget, 0)
    except Exception:
        pass
