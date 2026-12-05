"""Статична перевірка: жодного неімпортованого/невизначеного імені в модулях (ловить NameError до запуску)."""
import ast
import builtins
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP = {"__file__", "__name__"}


def undefined_names(path: pathlib.Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)):
        return []  # модулі з `import *` не перевіряємо
    known = set(dir(builtins)) | SKIP
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            known.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            known.add(n.name)
        elif isinstance(n, ast.arg):
            known.add(n.arg)
        elif isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            known.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            known.add(n.name)
        elif isinstance(n, ast.Global):
            known.update(n.names)
    return [(n.lineno, n.id) for n in ast.walk(tree)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in known]


def test_no_undefined_names():
    bad = []
    for f in sorted(ROOT.rglob("*.py")):
        if ".venv" in f.parts:
            continue
        bad += [f"{f.relative_to(ROOT)}:{ln}: {name}" for ln, name in undefined_names(f)]
    assert not bad, "Невизначені імена:\n" + "\n".join(bad)
    print("[OK] No undefined names in", ROOT.name)


if __name__ == "__main__":
    test_no_undefined_names()
