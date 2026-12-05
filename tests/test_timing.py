"""Спільна математика часу (core/timing.py): прев'ю = експорт, захисний хвіст 15 с (лише Pause), плашка без зациклення.
Запуск: python tests/test_timing.py"""
import os
import re
import subprocess
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="bl_timing_app_"))

from core.models import BannerProfile, Placement, Project, PatternTemplate, PAUSE, OVERLAY
from core.probe import probe, find_tool
from core.exporter import build_plan
from core.pattern import auto_fill_profile, generate
from core.timing import (TAIL_GUARD_S, banner_envelope, banner_opacity, clip_play_length, fit_before_tail,
                         latest_start, output_time, place_manual, tail_guard_start, visible_window)

FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_timing_")


def _sh(*a):
    subprocess.run([FF, "-v", "error", "-y", *a], check=True)


MAIN = os.path.join(TMP, "main.mp4")
BAN = os.path.join(TMP, "ban.mp4")            # плашка рівно 3 с
_sh("-f", "lavfi", "-i", "testsrc2=size=180x320:rate=30:duration=30", "-c:v", "libx264", "-preset", "ultrafast",
    "-pix_fmt", "yuv420p", MAIN)
_sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=180x320:r=30:d=3", "-vf", "drawbox=x=40:y=100:w=100:h=60:color=red:t=fill",
    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", BAN)
INFO = probe(MAIN)


def _num(x):
    return float(x)


def export_windows(plan, k):
    """З filter_complex експорту: (fade_in, fade_out_start, fade_out, enable_from, enable_to) для плашки k."""
    line = next(l for l in plan.fc_lines if l.endswith(f"[b{k}]"))
    fi = re.search(r"fade=t=in:st=0:d=([\d.]+)", line)
    fo = re.search(r"fade=t=out:st=([\d.]+):d=([\d.]+)", line)
    ov = next(l for l in plan.fc_lines if f"[b{k}]overlay=" in l)
    en = re.search(r"enable='between\(t,([\d.]+),([\d.]+)\)'", ov)
    assert en, ov
    return (_num(fi.group(1)) if fi else 0.0, _num(fo.group(1)) if fo else None, _num(fo.group(2)) if fo else 0.0,
            _num(en.group(1)), _num(en.group(2)))


def test_preview_matches_export():
    """Прев'ю (banner_envelope + output_time) і експорт дають ті самі вікна видимості й фейдів."""
    cases = [
        dict(fade_in=0.3, fade_out=2.5),                        # фейд довший за D/2 — колишня причина розбіжності
        dict(fade_in=0.0, fade_out=0.0, anim_type="fade", anim_dur=0.6),
        dict(fade_in=0.1, fade_out=0.4, anim_type="slide_up", anim_dur=0.5),
        dict(fade_in=1.9, fade_out=1.9, anim_type="pop", anim_dur=0.3),
    ]
    for c in cases:
        prof = BannerProfile(name="T", path=BAN, scale=0.5)
        pause = Placement(profile_id=prof.id, mode=PAUSE, start=2.0, duration=1.5, **c)
        over = Placement(profile_id=prof.id, mode=OVERLAY, start=6.0, duration=2.0, **c)
        plan = build_plan(Project(video_path=MAIN, placements=[pause, over]), {prof.id: prof}, INFO,
                          os.path.join(TMP, "x.mp4"), encoder="libx264")
        os.remove(plan.script_path)
        spans = [(pause.start, pause.duration)]
        # у плані експорту: спершу всі Pause, потім Overlay
        for k, (pl, out_start) in enumerate([(pause, pause.start), (over, output_time(over.start, spans))]):
            env = banner_envelope(pl.duration, pl.resolved(prof))
            a, b = visible_window(out_start, pl.duration)
            fi, fo_st, fo, en_a, en_b = export_windows(plan, k)
            assert abs(en_a - a) < 1e-4 and abs(en_b - b) < 1e-4, (c, k, (en_a, en_b), (a, b))
            assert abs(fi - env.fade_in) < 1e-4, (c, k, fi, env.fade_in)
            assert abs(fo - env.fade_out) < 1e-4, (c, k, fo, env.fade_out)
            if fo_st is not None:
                assert abs(fo_st - env.fade_out_start) < 1e-4, (c, k, fo_st, env.fade_out_start)
            # прев'ю: плашка повністю видима між фейдами і зникає рівно в кінці вікна
            mid = env.fade_in + (env.fade_out_start - env.fade_in) / 2
            if env.fade_out_start - env.fade_in > 0.02:
                assert banner_opacity(env, mid) == 1.0, (c, mid)
            assert banner_opacity(env, pl.duration + 0.01) == 0.0
    # Overlay після паузи зсувається на її тривалість (як у готовому відео)
    assert output_time(6.0, [(2.0, 1.5)]) == 7.5 and output_time(1.0, [(2.0, 1.5)]) == 1.0
    assert output_time(2.0, [(2.0, 1.5)]) == 3.5      # Overlay, що стартує разом із паузою, — після неї
    # фейд не довший за половину появи: раніше прев'ю брало 2.5 с і гасило плашку на 1 с раніше
    env = banner_envelope(2.0, dict(fade_out=2.5))
    assert env.fade_out == 1.0 and banner_opacity(env, 0.9) == 1.0
    print("[OK] preview and export: identical visible windows and fade windows")


def test_tail_guard():
    assert TAIL_GUARD_S == 15.0
    assert tail_guard_start(60.0) == 45.0 and tail_guard_start(8.0) == 0.0
    # Pause: старт до останніх 15 с — можна, у зоні — відмова
    assert fit_before_tail(44.0, 5.0, PAUSE, 60.0) == 5.0
    assert fit_before_tail(45.0, 5.0, PAUSE, 60.0) is None
    # Overlay: хвоста немає, але має доіграти до кінця відео повністю (не обрізається)
    assert fit_before_tail(50.0, 5.0, OVERLAY, 60.0) == 5.0
    assert fit_before_tail(55.0, 5.0, OVERLAY, 60.0) == 5.0         # закінчується рівно з відео
    assert fit_before_tail(56.0, 5.0, OVERLAY, 60.0) is None        # не доіграє — пропустити
    # ручне додавання: Pause як вище; Overlay зсувається раніше; довший за відео — відмова
    assert place_manual(44.0, 5.0, PAUSE, 60.0) == (44.0, 5.0) and place_manual(50.0, 5.0, PAUSE, 60.0) is None
    assert place_manual(50.0, 5.0, OVERLAY, 60.0) == (50.0, 5.0)
    assert place_manual(58.0, 5.0, OVERLAY, 60.0) == (55.0, 5.0)
    assert place_manual(2.0, 8.0, OVERLAY, 6.0) is None
    assert place_manual(5.0, 4.0, OVERLAY, 6.0) == (2.0, 4.0)       # коротке відео: Overlay можна, Pause — ні
    assert place_manual(1.0, 4.0, PAUSE, 6.0) is None
    # таймлайн: найпізніший старт
    assert latest_start(5.0, PAUSE, 60.0) == 44.99 and latest_start(5.0, OVERLAY, 60.0) == 55.0
    for mode in (PAUSE, OVERLAY):
        prof = BannerProfile(name="G", path=BAN, default_duration=4.0, auto_start=2.0, auto_gap_min=3.0,
                             auto_gap_max=3.0)
        pls = auto_fill_profile(prof, 60.0, mode)
        assert pls, mode
        if mode == PAUSE:
            assert all(p.start < 45.0 for p in pls), [p.start for p in pls]
            assert auto_fill_profile(prof, 11.0, mode) == []       # коротке відео цілком у захисній зоні
        else:
            assert all(p.start + p.duration <= 60.0 + 1e-6 and p.duration == 4.0 for p in pls), [(p.start, p.duration) for p in pls]
            assert max(p.start for p in pls) > 45.0                 # Overlay ставиться і в останні 15 с
            assert auto_fill_profile(prof, 11.0, mode)              # коротке відео: Overlay можна
        t = PatternTemplate(mode=mode, start=1.0, interval=5.0, duration=3.0, profile_ids=[prof.id])
        gen = generate(t, 60.0)
        if mode == PAUSE:
            assert all(p.start < 45.0 for p in gen)
        else:
            assert all(p.start + p.duration <= 60.0 + 1e-6 for p in gen)
    print("[OK] tail guard: Pause not in the last 15 s, Overlay only if it plays to the end")


def test_no_banner_loop():
    raw = probe(BAN).duration
    assert abs(clip_play_length(raw) - 3.0) < 0.05
    assert abs(clip_play_length(raw, 0.5, 0.5, 2.0) - 1.0) < 0.05      # обрізка й швидкість
    assert clip_play_length(0.0) is None and clip_play_length(None) is None   # зображення — без обмеження
    prof = BannerProfile(name="L", path=BAN, default_duration=8.0, auto_start=1.0, auto_gap_min=5.0, auto_gap_max=5.0)
    pls = auto_fill_profile(prof, 60.0, PAUSE, max_duration=clip_play_length(raw))
    assert pls and all(p.duration <= 3.0 + 0.05 for p in pls), [p.duration for p in pls]
    # старий проєкт: поява 8 с при кліпі 3 с — експорт не зациклює і обрізає до довжини кліпу
    old = Placement(profile_id=prof.id, mode=PAUSE, start=4.0, duration=8.0)
    plan = build_plan(Project(video_path=MAIN, placements=[old]), {prof.id: prof}, INFO,
                      os.path.join(TMP, "y.mp4"), encoder="libx264")
    os.remove(plan.script_path)
    assert "-stream_loop" not in plan.args, plan.args
    i = plan.args.index(BAN)
    t_arg = float(plan.args[plan.args.index("-t", i - 4) + 1])
    assert t_arg <= raw + 0.01, t_arg
    assert abs(plan.total_duration - (INFO.duration + clip_play_length(raw))) < 0.05, plan.total_duration
    assert old.duration == 8.0                     # сам проєкт експорт не змінює
    print("[OK] banner never loops: duration clamped to the clip length")


def test_old_profile_fields_ignored():
    d = BannerProfile(name="Old").to_dict()
    d.update(ai_bg_remove=True, ai_cutout_path="C:/x.mov")       # поля прибраного «Фон (ШІ)»
    p = BannerProfile.from_dict(d)
    assert p.name == "Old" and not hasattr(p, "ai_bg_remove")
    print("[OK] old library.json with AI-background fields still loads")


def test_profile_remembers_last_use():
    import json
    from core.models import remember_use, placement_from_profile
    # старий профіль без last_used відкривається зі значеннями за замовчуванням
    old = {k: v for k, v in BannerProfile(name="Old").to_dict().items() if k != "last_used"}
    p = BannerProfile.from_dict(old)
    assert p.last_used == {}
    assert (p.auto_smart_pause, p.auto_snap_radius, p.auto_replace) == (True, 1.5, True), "старі профілі — типові налаштування діалогу"
    pl0 = placement_from_profile(p, 1.0, 3.0)
    assert (pl0.cx, pl0.cy, pl0.scale, pl0.mode) == (None, None, None, p.auto_mode), "без пам'яті — значення профілю"
    # поява змінена — профіль пам'ятає позицію, розмір, ефекти, режим і тривалість
    pl = Placement(profile_id=p.id, mode=OVERLAY, start=2.0, duration=4.5, cx=0.2, cy=0.8, scale=0.5,
                   fade_in=0.3, anim_type="pop", audio=True)
    assert remember_use(p, pl) and not remember_use(p, pl)
    assert p.auto_mode == OVERLAY and p.default_duration == 4.5
    # round-trip через JSON (library.json)
    p2 = BannerProfile.from_dict(json.loads(json.dumps(p.to_dict())))
    assert p2.last_used == p.last_used and p2.last_used["cx"] == 0.2 and p2.last_used["anim_type"] == "pop"
    from core.store import Library
    lib_path = os.path.join(tempfile.mkdtemp(prefix="bl_lib_"), "library.json")
    lib = Library(lib_path); lib.profiles[p.id] = p; lib.save()
    assert Library(lib_path).profiles[p.id].last_used == p.last_used, "library.json зберігає last_used"
    with open(lib_path, "w", encoding="utf-8") as fh:            # старий library.json без last_used
        json.dump({"profiles": [old], "templates": []}, fh)
    assert Library(lib_path).profiles[old["id"]].last_used == {}
    nxt = placement_from_profile(p2, 7.0, 4.5)
    r = nxt.resolved(p2)
    assert (r["cx"], r["cy"], r["scale"], r["fade_in"], r["anim_type"], nxt.audio, nxt.mode) == (0.2, 0.8, 0.5, 0.3, "pop", True, OVERLAY)
    assert nxt.rotation is None, "поле, що збігається з профілем, успадковується (None)"
    # автозаповнення теж бере останні налаштування
    pls = auto_fill_profile(p2, 60.0, OVERLAY)
    assert pls and all(x.resolved(p2)["cx"] == 0.2 and x.resolved(p2)["scale"] == 0.5 for x in pls)
    print("[OK] profile remembers last-used appearance settings; old profiles load")


if __name__ == "__main__":
    test_preview_matches_export()
    test_tail_guard()
    test_no_banner_loop()
    test_old_profile_fields_ignored()
    test_profile_remembers_last_use()
    print("\nALL TIMING TESTS PASSED")
