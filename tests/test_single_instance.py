"""Один екземпляр (ui/single_instance.py): другий запуск передає шляхи першому і виходить;
замок процесу, що впав, не заважає новому запуску; після release() запуск проходить.
Запуск: python tests/test_single_instance.py"""
import os
import subprocess
import sys
import tempfile
import time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_inst_")

from PySide6.QtCore import QCoreApplication
from ui import single_instance as si

app = QCoreApplication([])
LOCK = os.path.join(tempfile.mkdtemp(), "instance.lock")
NAME = f"BannerLabTest-{os.getpid()}"
si.WAIT_LOCK_MS = 300

CHILD = f"""
import os, sys
sys.path.insert(0, {ROOT!r})
from PySide6.QtCore import QCoreApplication
from ui import single_instance as si
si.WAIT_LOCK_MS = 300
app = QCoreApplication([])
inst = si.SingleInstance({LOCK!r}, {NAME!r})
ok = inst.acquire(sys.argv[2:])
print("PRIMARY" if ok else ("BUSY" if inst.busy else "FORWARDED"), flush=True)
if sys.argv[1] == "crash" and ok:
    os._exit(3)                       # впав, не знявши замок
"""


def child(mode, *args):
    p = subprocess.Popen([sys.executable, "-c", CHILD, mode, *args], stdout=subprocess.PIPE, text=True,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    t_end = time.time() + 20
    while p.poll() is None and time.time() < t_end:
        app.processEvents(); time.sleep(0.01)
    return (p.stdout.read() if p.stdout else "").strip()


# 1) перший екземпляр — головний; другий передає шляхи і виходить
main = si.SingleInstance(LOCK, NAME)
assert main.acquire([]) and main.server is not None
got = []
main.server.activated.connect(got.append)
out = child("normal", "C:\\a.mp4", "D:\\b.bsproj")
for _ in range(50):
    app.processEvents(); time.sleep(0.01)
assert out == "FORWARDED", out
assert got == [["C:\\a.mp4", "D:\\b.bsproj"]], got
print("[OK] second launch forwards paths to the running instance")

# 2) після release (вихід/перезапуск) новий запуск стає головним
main.release()
assert child("normal") == "PRIMARY"
print("[OK] after release a new launch becomes primary (restart is not blocked)")

# 3) процес упав із замком — новий запуск не блокується (застарілий замок за PID)
assert child("crash") == "PRIMARY"
assert child("normal") == "PRIMARY", "замок мертвого процесу мав бути знятий"
print("[OK] stale lock of a crashed process is taken over")
