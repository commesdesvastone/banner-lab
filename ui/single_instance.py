"""Один екземпляр програми на користувача.

Звіт 1.6.3: два запуски з різницею в 1 с, обидва писали ui_state.tmp — PermissionError закрив програму.
Тепер другий запуск передає шляхи з командного рядка першому (той виходить на передній план) і завершується.

Блокування — QLockFile у %APPDATA%\\BannerStudio (сам знімає «застарілий» замок процесу, що впав).
Перезапуск не блокується: оновлення (apply_update.bat) чекає завершення старого процесу, Inno Setup
закриває програму сам, а на виході замок знімається вже в aboutToQuit; новий запуск ще й чекає до 5 с.
"""
from __future__ import annotations
import hashlib
import json
from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from core.applog import get_logger
from core.store import app_dir

_log = get_logger(__name__)
WAIT_LOCK_MS = 5000


def server_name() -> str:
    return "BannerLab-" + hashlib.sha1(str(app_dir()).lower().encode("utf-8")).hexdigest()[:10]


def send_to_running(args: list[str], name: str | None = None, timeout_ms: int = 1500) -> bool:
    """Передати шляхи запущеному екземпляру. True — він відповів."""
    s = QLocalSocket()
    s.connectToServer(name or server_name())
    if not s.waitForConnected(timeout_ms):
        return False
    s.write(json.dumps(args).encode("utf-8") + b"\n")
    s.flush()
    ok = s.waitForReadyRead(timeout_ms) and bytes(s.readAll().data()).startswith(b"ok")
    s.disconnectFromServer()
    return ok


class InstanceServer(QObject):
    """Слухає другі запуски; activated(list[str]) — шляхи з їхнього командного рядка."""
    activated = Signal(list)

    def __init__(self, name: str | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.name = name or server_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.server.listen(self.name):
            QLocalServer.removeServer(self.name)      # залишок після збою (на Unix)
            if not self.server.listen(self.name):
                _log.warning("Не вдалося відкрити канал екземпляра: %s", self.server.errorString())
        self.server.newConnection.connect(self._on_conn)

    def _on_conn(self) -> None:
        while self.server.hasPendingConnections():
            c = self.server.nextPendingConnection()
            c.readyRead.connect(lambda c=c: self._read(c))
            c.disconnected.connect(c.deleteLater)

    def _read(self, c: QLocalSocket) -> None:
        if not c.canReadLine():
            return
        try:
            args = json.loads(bytes(c.readLine().data()).decode("utf-8") or "[]")
        except ValueError:
            args = []
        c.write(b"ok\n")
        c.flush()
        self.activated.emit([a for a in args if isinstance(a, str)] if isinstance(args, list) else [])

    def close(self) -> None:
        self.server.close()


class SingleInstance:
    """acquire(args): True — це головний екземпляр; False — передано іншому, треба вийти."""

    def __init__(self, lock_path: str | None = None, name: str | None = None):
        self.lock = QLockFile(lock_path or str(app_dir() / "instance.lock"))
        self.lock.setStaleLockTime(0)                 # застарілість — лише за PID, не за часом
        self.name = name
        self.server: InstanceServer | None = None
        self.busy = False                              # інший екземпляр є, але не відповідає

    def acquire(self, args: list[str]) -> bool:
        if not self.lock.tryLock(100):
            if send_to_running(args, self.name):
                _log.info("Програма вже запущена — передано %d шляхів", len(args))
                return False
            # старий екземпляр закривається (перезапуск) або завис: чекаємо, поки звільнить замок
            if not self.lock.tryLock(WAIT_LOCK_MS):
                self.busy = True
                _log.warning("Інший екземпляр тримає замок і не відповідає")
                return False
        self.server = InstanceServer(self.name)
        return True

    def release(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None
        self.lock.unlock()
