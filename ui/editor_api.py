"""Вузький інтерфейс між головним вікном і прев'ю/таймлайном (docs/adr/0002, завдання 01).

`preview.py` і `timeline.py` не знають про головне вікно:
- читають стан лише через `EditorContext` (тільки читання);
- про дії повідомляють сигналами `EditorBus` (або власними сигналами віджета).
Підключення сигналів до методів вікна — в `connect_editor_bus()`. Коли з'явиться `ProjectController`,
`EditorContext` стане тонкою обгорткою над ним, а прев'ю й таймлайн не зміняться.
"""
from PySide6.QtCore import QObject, Signal


class EditorContext:
    """Стан редактора для прев'ю й таймлайна — тільки читання. Єдине місце, що знає про вікно."""

    def __init__(self, win):
        self._win = win

    # --- сцена і режими ---
    @property
    def scene(self):
        return self._win.scene

    @property
    def eyedrop(self) -> bool:
        return bool(getattr(self._win, "eyedrop", False))

    # --- проєкт ---
    @property
    def project(self):
        return self._win.project

    @property
    def info(self):
        return self._win.info

    @property
    def selected_id(self):
        return getattr(self._win, "selected_id", None)

    @property
    def selected_ids(self) -> list:
        return list(getattr(self._win, "selected_ids", []) or [])

    @property
    def queue_len(self) -> int:
        """Скільки відео в пачці (0/1 — одне відео)."""
        return len(getattr(self._win, "_video_queue", []) or [])

    def has_clipboard(self) -> bool:
        return bool(getattr(self._win, "_clipboard_pl", None))

    def placement_by_id(self, pid):
        return self._win.placement_by_id(pid)

    def playable_pauses(self) -> list:
        """Pause, що будуть у готовому відео (є файл плашки), — для часу готового ролика на таймлайні."""
        return self._win.playable_pauses()

    def profile_of(self, profile_id):
        return self._win.profile_of(profile_id)

    def video_size(self) -> tuple[int, int]:
        return self._win.video_size()

    def current_item_pos(self, pid) -> tuple[float, float]:
        return self._win.current_item_pos(pid)


class EditorBus(QObject):
    """Дії користувача в прев'ю. Сигнали синхронні (один потік GUI): після emit стан уже оновлено."""
    undoSnapshotRequested = Signal()            # перед зміною — знімок для Ctrl+Z
    selectRequested = Signal(object)            # id появи | None
    itemMoved = Signal(str, float, float)       # id, cx, cy (частки кадру)
    itemScaled = Signal(str, float)             # id, scale
    itemMoveFinished = Signal(str)              # id
    centerGuidesChanged = Signal(bool, bool)    # вертикальна, горизонтальна напрямна
    colorPicked = Signal(str)                   # #RRGGBB з піпетки


def connect_editor_bus(bus: EditorBus, win):
    """Підключає дії з прев'ю до методів головного вікна."""
    bus.undoSnapshotRequested.connect(lambda: win.push_undo() if hasattr(win, "push_undo") else None)
    bus.selectRequested.connect(win.select_placement)
    bus.itemMoved.connect(win.on_item_moved)
    bus.itemScaled.connect(win.on_item_scaled)
    bus.itemMoveFinished.connect(win.on_item_move_finished)
    bus.centerGuidesChanged.connect(win.set_center_guides)
    bus.colorPicked.connect(win.on_color_picked)
