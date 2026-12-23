"""Очікування в UI-тестах замість QTest.qWait.

qWait тримає GIL увесь час очікування. Якщо всередині нього плеєр Qt чекає на завершення свого потоку, а той
потік просить GIL (сповіщає об'єкт, створений із Python), обидва чекають вічно: тест зависає. Тут GIL віддається,
як у справжньому циклі подій програми (app.exec)."""
import time

from PySide6.QtCore import QCoreApplication, QEvent


def qwait(ms: int) -> None:
    t_end = time.monotonic() + ms / 1000
    while True:
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)     # як qWait: виконати deleteLater()
        if time.monotonic() >= t_end:
            return
        time.sleep(0.002)
