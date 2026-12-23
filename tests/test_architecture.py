"""Архітектурні правила (docs/adr/0002-layers.md): перевіряє імпорти й виклики без запуску програми.
Запуск: python tests/test_architecture.py"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Функції core/probe, якими запускають ffmpeg/ffprobe. У ui/ їх не імпортують і не викликають.
FFMPEG_RUNNERS = {"find_tool", "run_cmd", "_NOWIN"}
# Віджети редактора: стан лише через EditorContext (ui/editor_api.py), дії — сигналами.
EDITOR_WIDGETS = ("ui/preview.py", "ui/timeline.py")


def modules(sub):
    for f in sorted((ROOT / sub).rglob("*.py")):
        yield f.relative_to(ROOT).as_posix(), ast.parse(f.read_text(encoding="utf-8"))


def imported(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            yield from (a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            yield n.module


def _name(node):
    return getattr(node, "id", getattr(node, "attr", ""))


def test_core_has_no_qt_and_no_ui():
    bad = [f"{p}: import {m}" for p, t in modules("core") for m in imported(t)
           if m.split(".")[0] in ("PySide6", "ui")]
    assert not bad, "core/ не має залежати від Qt чи ui/ (правило №3):\n" + "\n".join(bad)
    print("[OK] core/ has no PySide6 / ui imports")


def test_ffmpeg_only_from_core():
    bad = []
    for p, t in modules("ui"):
        for n in ast.walk(t):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("core"):
                bad += [f"{p}:{n.lineno} import {a.name}" for a in n.names if a.name in FFMPEG_RUNNERS]
            elif isinstance(n, ast.Call) and _name(n.func) in FFMPEG_RUNNERS:
                bad.append(f"{p}:{n.lineno} {_name(n.func)}()")
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in ("ffmpeg", "ffprobe"):
                bad.append(f"{p}:{n.lineno} '{n.value}'")
    assert not bad, "FFmpeg/FFprobe запускає лише core/ — винеси виклик у функцію core/:\n" + "\n".join(bad)
    print("[OK] ui/ does not launch ffmpeg directly")


def test_no_core_to_ui_cycles():
    # core.* не імпортує нічого з кореня проєкту, крім core.*
    bad = [f"{p}: import {m}" for p, t in modules("core") for m in imported(t) if m.split(".")[0] in ("main", "tests")]
    assert not bad, "\n".join(bad)
    print("[OK] core/ is self-contained")


def test_no_qwait_in_tests():
    bad = [p.name for p in (ROOT / "tests").glob("test_*.py")
           if p.name != "test_architecture.py" and "QTest.qWait(" in p.read_text(encoding="utf-8")]
    assert not bad, "QTest.qWait тримає GIL і зрідка зависає з плеєром Qt — бери tests/qtwait.py: " + ", ".join(bad)
    print("[OK] tests wait without holding the GIL")


def test_editor_widgets_do_not_know_main_window():
    api = ast.parse((ROOT / "ui/editor_api.py").read_text(encoding="utf-8"))
    ctx_cls = next(n for n in api.body if isinstance(n, ast.ClassDef) and n.name == "EditorContext")
    allowed = {f.name for f in ctx_cls.body if isinstance(f, ast.FunctionDef) and not f.name.startswith("_")}
    bad = []
    for p in EDITOR_WIDGETS:
        t = ast.parse((ROOT / p).read_text(encoding="utf-8"))
        for n in ast.walk(t):
            if isinstance(n, ast.Attribute) and n.attr == "win":
                bad.append(f"{p}:{n.lineno} .win")
            elif isinstance(n, ast.Name) and n.id == "win":
                bad.append(f"{p}:{n.lineno} win")
            elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1].startswith(("main_window", "mw_")):
                bad.append(f"{p}:{n.lineno} import {n.module}")
            elif isinstance(n, ast.Attribute) and _name(n.value) == "ctx" and n.attr not in allowed:
                bad.append(f"{p}:{n.lineno} ctx.{n.attr} (немає в EditorContext)")
    assert not bad, ("preview/timeline не звертаються до головного вікна: стан — через EditorContext, "
                     "дії — сигналами (ui/editor_api.py):\n" + "\n".join(bad))
    print("[OK] preview/timeline use EditorContext + signals only")


if __name__ == "__main__":
    test_core_has_no_qt_and_no_ui()
    test_ffmpeg_only_from_core()
    test_no_core_to_ui_cycles()
    test_no_qwait_in_tests()
    test_editor_widgets_do_not_know_main_window()
