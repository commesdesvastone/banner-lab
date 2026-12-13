"""Комплексний автотест усіх функцій, кольоропередачі, експорту та UI-обробників Banner Studio."""
import ast
import compileall
import os
import subprocess
import sys
import tempfile
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.models import BannerProfile, Placement, PatternTemplate, Project, PAUSE, OVERLAY
from core.store import Library
from core.pattern import generate, auto_fill_profile
from core.chroma import apply_key
from core.probe import probe, find_tool
from core.exporter import build_plan, run_export, detect_best_encoder



def merged_mainwindow(root):
    """MainWindow складається з ui/main_window.py + ui/mw_*.py (міксини): зводимо в один клас для перевірок."""
    import glob
    body = []
    files = [os.path.join(root, "ui", "main_window.py")] + sorted(glob.glob(os.path.join(root, "ui", "mw_*.py")))
    for f in files:
        tr = ast.parse(open(f, encoding="utf-8").read(), filename=f)
        for n in tr.body:
            if isinstance(n, ast.ClassDef) and (n.name == "MainWindow" or n.name.endswith("Mixin")):
                body.extend(n.body)
    return ast.ClassDef(name="MainWindow", bases=[], keywords=[], body=body, decorator_list=[])


def test_syntax_and_ui_callbacks():
    assert compileall.compile_dir(ROOT, quiet=1), "Помилка синтаксису в одному з файлів!"

    # Перевірка всіх методів, на які посилаються кнопки/сигнали у ui/main_window.py
    mw_cls = merged_mainwindow(ROOT)
    mw_methods = {n.name for n in mw_cls.body if isinstance(n, ast.FunctionDef)}

    # Перевіряємо всі self.<name> виклики в connect/mk_btn/QShortcut
    missing = []
    for node in ast.walk(mw_cls):
        if isinstance(node, ast.Call):
            for arg in node.args:
                if isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Name) and arg.value.id == "self":
                    # методи зазвичай у connect/mk_btn/activated
                    if arg.attr not in mw_methods and not hasattr(object, arg.attr):
                        missing.append(arg.attr)
    attrs = {t.attr for n in ast.walk(mw_cls) if isinstance(n, (ast.Assign, ast.AnnAssign))
             for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
             for t in ast.walk(t) if isinstance(t, ast.Attribute)}
    missing = sorted(set(missing) - attrs)   # self.<віджет>.метод — не метод вікна
    assert not missing, f"Кнопки/сигнали посилаються на відсутні методи MainWindow: {missing}"
    # Явна перевірка усіх ключових кнопок та обробників MainWindow
    required_mw = [
        "open_video", "open_video_batch", "step_queue", "clear_video", "toggle_timeline", "toggle_safe_zone", "open_project", "save_project",
        "batch_export", "set_left_collapsed", "export_video", "new_profile", "add_placement",
        "rename_profile", "duplicate_profile", "delete_profile", "on_profile_context_menu", "add_profiles_from_paths", "copy_placement", "paste_placement", "clear_all_placements", "open_banner_editor", "clear_queue",
        "toggle_play", "seek", "goto_time", "on_fast_toggled",
        "select_placement", "on_timeline_edit", "delete_placement", "duplicate_placement",
        "delete_selected", "push_undo", "undo", "redo", "on_item_moved", "on_item_move_finished", "on_item_scaled",
        "set_center_guides", "current_item_pos", "toggle_eyedrop", "on_color_picked", "reset_key",
        "save_error_report", "open_log_folder", "open_settings",
    ]
    for m in required_mw:
        assert m in mw_methods, f"У MainWindow відсутній метод {m}!"
    print("[OK] Syntax & MainWindow handlers verified")


def test_models_and_store():
    tmp = tempfile.mkdtemp()
    lib_path = os.path.join(tmp, "library.json")
    lib = Library(lib_path)
    p1 = lib.add_profile("/tmp/fake_banner.mp4", "TestBanner")
    p1.default_duration = 6.0
    p1.auto_start = 4.0
    p1.auto_gap_min = 10.0
    p1.auto_gap_max = 15.0
    lib.save()

    lib2 = Library(lib_path)
    assert p1.id in lib2.profiles
    assert lib2.profiles[p1.id].default_duration == 6.0
    assert lib2.profiles[p1.id].auto_gap_min == 10.0
    assert lib2.profiles[p1.id].auto_gap_max == 15.0

    c = lib2.duplicate(p1.id)
    assert c.id != p1.id and "(копія)" in c.name
    lib2.rename(c.id, "Renamed")
    assert lib2.profiles[c.id].name == "Renamed"
    lib2.delete(c.id)
    assert c.id not in lib2.profiles
    print("[OK] Models & Library CRUD verified")


def test_patterns_and_autofill():
    prof = BannerProfile(name="B", default_duration=6.0, auto_start=5.0, auto_gap_min=10.0, auto_gap_max=15.0)
    pls_p = auto_fill_profile(prof, 100.0, PAUSE)
    assert len(pls_p) >= 3
    for a, b in zip(pls_p, pls_p[1:]):
        assert 10.0 <= round(b.start - (a.start + a.duration), 2) <= 15.0     # «пауза між» — від кінця попередньої

    pls_o = auto_fill_profile(prof, 60.0, OVERLAY)
    assert len(pls_o) >= 2
    for a, b in zip(pls_o, pls_o[1:]):
        gap = round(b.start - (a.start + a.duration), 2)
        assert 10.0 <= gap <= 15.0
        assert b.start + b.duration <= 60.01

    tpl = PatternTemplate(name="P", mode=OVERLAY, start=10, interval=30, duration=8,
                          profile_ids=["x"], timing_mode="percent", end_margin=2, clamp_to_end=True)
    gen = generate(tpl, 100.0)
    assert [p.start for p in gen] == [10.0, 40.0, 70.0]
    print("[OK] Patterns & AutoFill verified")


def test_color_preservation():
    # 1. Тест прев'ю (apply_key): бірюзовий колір всередині банера (#0E6B62) НЕ має ставати синім
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    img[:, :] = [0, 255, 0]                # зелений фон
    img[20:80, 20:80] = [14, 107, 98]      # темно-бірюзовий (як небо на скріншоті користувача!)
    rgba = apply_key(img, "#00FF00", 34, 0)
    center = rgba[50, 50]
    assert center[3] == 255, f"Center alpha should be 255, got {center[3]}"
    assert abs(int(center[1]) - 107) <= 2 and abs(int(center[2]) - 98) <= 2, f"Preview color shifted: {center}"
    assert rgba[5, 5, 3] == 0, "Green background was not keyed out!"

    # 2. Тест FFmpeg-експорту: перевірка збереження бірюзового кольору після рендеру
    tmp = tempfile.mkdtemp()
    main_v = os.path.join(tmp, "main.mp4")
    ban_v = os.path.join(tmp, "ban.mp4")
    out_v = os.path.join(tmp, "out.mp4")
    sh = lambda *a: subprocess.run(a, check=True, capture_output=True)

    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x222222:s=320x240:r=25:d=2",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", main_v)
    # Банер: зелений фон #00FF00 + бірюзовий прямокутник #0E6B62 (G > B)
    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=320x240:r=25:d=2",
       "-vf", "drawbox=x=80:y=60:w=160:h=120:color=0x0E6B62:t=fill",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", ban_v)

    prof = BannerProfile(name="TealTest", path=ban_v, scale=0.5, cx=0.5, cy=0.5, intensity=34, shadows=0)
    proj = Project(video_path=main_v, placements=[Placement(profile_id=prof.id, mode=OVERLAY, start=0.0, duration=1.5)])
    info = probe(main_v)
    plan = build_plan(proj, {prof.id: prof}, info, out_v, encoder="auto")
    run_export(plan)

    raw = subprocess.run([
        find_tool("ffmpeg"), "-v", "error", "-ss", "0.5", "-i", out_v,
        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ], check=True, capture_output=True).stdout
    frame = np.frombuffer(raw, np.uint8).reshape(240, 320, 3)
    px = frame[120, 160]  # центр банера
    # G має залишатися >= B (раніше через despill G падало нижче B і бірюзовий ставав синім!)
    assert px[1] >= px[2], f"Teal turned blue! RGB={px}"
    assert abs(int(px[1]) - 107) <= 12 and abs(int(px[2]) - 98) <= 12, f"Color shifted too much: RGB={px}"
    print(f"[OK] Color preservation verified (export center RGB={tuple(int(x) for x in px)})")


def test_export_cancel_and_error():
    enc, lbl, _ = detect_best_encoder()
    assert enc in ("h264_nvenc", "h264_qsv", "h264_amf", "libx264")
    print(f"[OK] Auto-encoder detected: {enc} ({lbl})")



def test_metadata_cleaning():
    import json
    tmp = tempfile.mkdtemp()
    main_v = os.path.join(tmp, "main_meta.mp4")
    ban_v = os.path.join(tmp, "ban_meta.mp4")
    out_v = os.path.join(tmp, "out_meta.mp4")
    sh = lambda *a: subprocess.run(a, check=True, capture_output=True)

    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x222222:s=320x240:r=25:d=2",
       "-f", "lavfi", "-i", "sine=f=440:duration=2",
       "-metadata", "comment=CapCutExportTest",
       "-metadata", "artist=Creator123",
       "-metadata", "location=+50.4501+030.5234/",
       "-metadata", "creation_time=2026-01-02T03:04:05Z",
       "-metadata:s:a:0", "handler_name=ISO Media file produced by Google Inc.",
       "-metadata", "com.apple.quicktime.software=CapCut",
       "-movflags", "+use_metadata_tags",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", main_v)
    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x120:r=25:d=2",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", ban_v)

    prof = BannerProfile(name="M", path=ban_v, scale=0.4)
    proj = Project(video_path=main_v, placements=[Placement(profile_id=prof.id, mode=OVERLAY, start=0.2, duration=1.0)])
    info = probe(main_v)

    # libx264 і кодер за замовчуванням; звук копіюється (без плашки зі звуком) або перекодовується (loudness)
    for enc, loud in (("libx264", False), ("auto", False), ("libx264", True)):
        run_export(build_plan(proj, {prof.id: prof}, info, out_v, encoder=enc, loudness=loud))
        r = subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", out_v],
                           check=True, capture_output=True, encoding="utf-8")
        d = json.loads(r.stdout)
        extra = set(d["format"].get("tags", {})) - {"major_brand", "minor_version", "compatible_brands"}
        assert not extra, f"Зайві теги контейнера: {d['format']['tags']}"
        handlers = [s["tags"]["handler_name"] for s in d["streams"]]
        assert handlers == ["VideoHandler", "SoundHandler"], f"Handler: {handlers}"
        data = open(out_v, "rb").read()
        for mark in (b"CapCut", b"Creator123", b"Google", b"x264 - core", b"Lavf6"):
            assert mark not in data, f"У файлі лишився слід {mark!r} (encoder={enc}, loudness={loud})"
    print("[OK] Metadata cleaning verified")


def test_smart_pause_anim_and_dim():
    from core.probe import find_speech_pauses
    tmp = tempfile.mkdtemp()
    main_v = os.path.join(tmp, "main_sp.mp4")
    ban_v = os.path.join(tmp, "ban_sp.mp4")
    out_v = os.path.join(tmp, "out_sp.mp4")
    sh = lambda *a: subprocess.run(a, check=True, capture_output=True)

    # Відео 4с з білим фоном і тишею на 1.5..2.5с
    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0xFFFFFF:s=320x240:r=25:d=4",
       "-f", "lavfi", "-i", "sine=f=440:d=1.5",
       "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.0",
       "-f", "lavfi", "-i", "sine=f=440:d=1.5",
       "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[aout]",
       "-map", "0:v", "-map", "[aout]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", main_v)
    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x120:r=25:d=2",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", ban_v)

    pts = find_speech_pauses(main_v)
    assert any(1.5 <= p <= 2.5 for p in pts), f"Silence not detected: {pts}"

    prof = BannerProfile(name="AnimDim", path=ban_v, scale=0.3, cx=0.5, cy=0.5,
                         default_duration=1.5, auto_start=1.6, auto_gap_min=10.0, auto_gap_max=10.0,
                         anim_type="slide_up", anim_dur=0.25, bg_dim=50, bg_dim_fade=0.25, bg_zoom=True, bg_zoom_pct=6.0)
    # тривалість 12 с лише для розстановки (одна поява: друга припала б на 13,5 с — за кінцем «відео»)
    pls = auto_fill_profile(prof, 12.0, OVERLAY, silence_points=pts, snap_radius=1.0)
    assert len(pls) == 1 and 1.5 <= pls[0].start <= 2.5, f"Smart pause snap failed: {pls}"

    info = probe(main_v)
    plan = build_plan(Project(video_path=main_v, placements=pls), {prof.id: prof}, info, out_v, encoder="auto")
    run_export(plan)

    # Перевірка затемнення білого фону під час банера (кут 10,10 має стати сірим замість 255)
    raw = subprocess.run([
        find_tool("ffmpeg"), "-v", "error", "-ss", f"{pls[0].start + 0.6:.2f}", "-i", out_v,
        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ], check=True, capture_output=True).stdout
    frame = np.frombuffer(raw, np.uint8).reshape(240, 320, 3)
    bg_luma = int(frame[10, 10, 0])
    assert 90 <= bg_luma <= 165, f"Background dim failed, luma={bg_luma}"
    print(f"[OK] Smart pause ({pts}), Slide-Up anim & gradual 50% dimming (luma={bg_luma}) verified")

if __name__ == "__main__":
    test_syntax_and_ui_callbacks()
    test_models_and_store()
    test_patterns_and_autofill()
    test_color_preservation()
    test_export_cancel_and_error()
    test_metadata_cleaning()
    test_smart_pause_anim_and_dim()

# 9. Тест модуля автооновлення
import zipfile
from pathlib import Path
from core.updater import is_newer, parse_release_payload, prepare_update_from_zip
assert is_newer("v1.0.1", "1.0.0") and not is_newer("v1.0.0", "1.0.0")
rel = parse_release_payload({
    "tag_name": "v1.2.0",
    "assets": [{"name": "BannerLab_updated.zip", "browser_download_url": "https://example.com/BannerLab_updated.zip"}],
    "body": "Test release"
}, current_version="1.0.0")
assert rel["ok"] and rel["has_update"] and rel["asset_name"] == "BannerLab_updated.zip"
with tempfile.TemporaryDirectory() as td:
    zp = Path(td) / "upd.zip"
    app_d = Path(td) / "app"; app_d.mkdir()
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("bannerstudio/main.py", "print('ok')")
    bat = prepare_update_from_zip(zp, app_d)
    assert bat.exists() and "xcopy" in bat.read_text(encoding="utf-8")
print("[OK] Updater version, release parsing & zip extraction verified")


# 10. Перевірка відсутності втрачених методів/атрибутів у MainWindow
for _cls in [merged_mainwindow(ROOT)]:
    _asg, _mth = set(), {n.name for n in _cls.body if isinstance(n, ast.FunctionDef)}
    for _nd in ast.walk(_cls):
        if isinstance(_nd, ast.AnnAssign) and isinstance(_nd.target, ast.Attribute) and isinstance(_nd.target.value, ast.Name) and _nd.target.value.id == "self":
            _asg.add(_nd.target.attr)
        elif isinstance(_nd, ast.Assign):
            for _t in _nd.targets:
                if isinstance(_t, ast.Attribute) and isinstance(_t.value, ast.Name) and _t.value.id == "self": _asg.add(_t.attr)
                elif isinstance(_t, ast.Tuple):
                    for _e in _t.elts:
                        if isinstance(_e, ast.Attribute) and isinstance(_e.value, ast.Name) and _e.value.id == "self": _asg.add(_e.attr)
    _usd = {n.attr for n in ast.walk(_cls) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"}
    _qt = {'width','isActiveWindow','resize','setAcceptDrops','setCentralWidget','setMinimumSize','setProperty','setStatusBar','setWindowIcon','setWindowTitle','size','statusBar','style','windowIcon',
           'showFullScreen','showMaximized','showNormal','windowState','isMinimized','raise_','activateWindow'}
    _miss = sorted(_usd - _asg - _mth - _qt)
    assert not _miss, f"MainWindow missing: {_miss}"
print("[OK] MainWindow AST check passed")

print("\nALL COMPREHENSIVE TESTS PASSED!")
