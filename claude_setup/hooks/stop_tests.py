"""Stop: якщо в цій відповіді змінювались .py — швидкі тести; якщо експорт — ще й test_pipeline.py.
Якщо тест упав, Claude не закінчує відповідь, а виправляє (не більше 3 спроб поспіль)."""
import subprocess
from _common import read_input, block, ROOT, PY, STATE

QUICK = ["tests/test_static.py", "tests/test_imports.py", "tests/test_architecture.py", "tests/test_ui_construct.py"]
data = read_input()
py_dirty, export_dirty = STATE / "py_dirty", STATE / "export_dirty"
tries = STATE / "stop_tries"
if not py_dirty.exists() and not export_dirty.exists():
    raise SystemExit(0)

n = int(tries.read_text() or 0) if tries.exists() else 0
if data.get("stop_hook_active") and n >= 3:
    for f in (py_dirty, export_dirty, tries):
        f.unlink(missing_ok=True)
    raise SystemExit(0)  # 3 спроби не допомогли — віддаємо людині

tests = QUICK + (["tests/test_pipeline.py"] if export_dirty.exists() else [])
for t in tests:
    p = subprocess.run([str(PY), t], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=900)
    if p.returncode != 0:
        tries.write_text(str(n + 1))
        tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-20:])
        block(f"Тест {t} впав (спроба {n + 1}/3). Знайди причину й виправ, тест не вимикай:\n{tail}")

for f in (py_dirty, export_dirty, tries):
    f.unlink(missing_ok=True)
