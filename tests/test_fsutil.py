"""Атомарний запис (core/fsutil.py): заблокований файл не валить програму.
Звіт 1.6.3: PermissionError на ui_state.tmp із слота Qt закрив програму. Запуск: python tests/test_fsutil.py"""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest import mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_fsutil_")

from core import fsutil, store
from core.settings import load_settings, save_settings

d = Path(tempfile.mkdtemp())
dst = d / "a.json"

# звичайний запис і унікальні tmp з тим самим розширенням
assert fsutil.write_text(dst, "1") and dst.read_text(encoding="utf-8") == "1"
t1, t2 = fsutil.tmp_for(dst), fsutil.tmp_for(dst)
assert t1 != t2 and t1.suffix == ".json" and str(os.getpid()) in t1.name, (t1, t2)

# тимчасова блокировка: повтор os.replace проходить
real = os.replace
calls = {"n": 0}


def flaky(a, b):
    calls["n"] += 1
    if calls["n"] < 3:
        raise PermissionError(13, "Permission denied")
    return real(a, b)


with mock.patch("core.fsutil.time.sleep"), mock.patch("core.fsutil.os.replace", flaky):
    assert fsutil.write_text(dst, "2"), "повтори мали пройти"
assert dst.read_text(encoding="utf-8") == "2" and calls["n"] == 3

# постійна блокировка: False, без винятку, tmp прибрано, старий файл цілий
with mock.patch("core.fsutil.time.sleep"), \
        mock.patch("core.fsutil.os.replace", side_effect=PermissionError(13, "Permission denied")):
    assert fsutil.write_text(dst, "3") is False
    assert store.save_ui_state({"x": 1}) is False, "стан UI: без винятку"
    assert save_settings({"autosave_s": 30}, d / "s.json") is False
    lib = store.Library(d / "library.json")
    assert lib.save() is False
assert dst.read_text(encoding="utf-8") == "2"
assert not list(d.glob("*.tmp*")), list(d.glob("*.tmp*"))

# запис самого tmp неможливий (папка недоступна) — теж False
with mock.patch.object(Path, "write_text", side_effect=PermissionError(13, "denied")):
    assert store.save_ui_state({"x": 1}) is False

# два «екземпляри» пишуть ui_state паралельно — жодного винятку, файл валідний JSON
errs: list[BaseException] = []


def writer(k):
    try:
        for i in range(40):
            store.save_ui_state({"k": k, "i": i})
    except BaseException as e:   # noqa: BLE001
        errs.append(e)


th = [threading.Thread(target=writer, args=(k,)) for k in range(4)]
[t.start() for t in th]
[t.join() for t in th]
assert not errs, errs
assert isinstance(json.loads((store.app_dir() / "ui_state.json").read_text(encoding="utf-8")), dict)
assert load_settings(d / "s.json")   # не існує → типові, без винятку
print("[OK] fsutil: retries, no exceptions on locked files, unique tmp")
