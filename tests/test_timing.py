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
from core.timing import (TAIL_GUARD_S, overlaps, place_pause_free, banner_envelope, banner_opacity, clip_play_length, fit_before_tail,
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
    # Pause: уся поява (start … start + duration) має закінчитися до останніх 15 с; заходить у зону — відмова
    assert fit_before_tail(40.0, 5.0, PAUSE, 60.0) == 5.0
    assert fit_before_tail(41.0, 5.0, PAUSE, 60.0) is None
    assert fit_before_tail(45.0, 5.0, PAUSE, 60.0) is None
    # Overlay: хвоста немає, не вистачає місця — обрізається кінцем відео
    assert fit_before_tail(50.0, 5.0, OVERLAY, 60.0) == 5.0
    assert fit_before_tail(55.0, 5.0, OVERLAY, 60.0) == 5.0         # закінчується рівно з відео
    assert fit_before_tail(56.0, 5.0, OVERLAY, 60.0) == 4.0
    assert fit_before_tail(59.9, 5.0, OVERLAY, 60.0) is None        # менше MIN_PLACE_DUR — пропустити
    # ручне додавання: Pause як вище; Overlay лишається на місці й обрізається
    assert place_manual(40.0, 5.0, PAUSE, 60.0) == (40.0, 5.0) and place_manual(44.0, 5.0, PAUSE, 60.0) is None
    assert place_manual(50.0, 5.0, OVERLAY, 60.0) == (50.0, 5.0)
    assert place_manual(58.0, 5.0, OVERLAY, 60.0) == (58.0, 2.0)
    assert place_manual(2.0, 8.0, OVERLAY, 6.0) == (2.0, 4.0)
    assert place_manual(5.0, 4.0, OVERLAY, 6.0) == (5.0, 1.0)       # коротке відео: Overlay можна, Pause — ні
    assert place_manual(1.0, 4.0, PAUSE, 6.0) is None
    # таймлайн: найпізніший старт
    assert latest_start(5.0, PAUSE, 60.0) == 40.0 and latest_start(5.0, OVERLAY, 60.0) == 59.75
    for mode in (PAUSE, OVERLAY):
        prof = BannerProfile(name="G", path=BAN, default_duration=4.0, auto_start=2.0, auto_interval=7.0)
        pls = auto_fill_profile(prof, 60.0, mode)
        assert pls, mode
        if mode == PAUSE:
            assert all(p.start + p.duration <= 45.0 + 1e-6 for p in pls), [p.start for p in pls]
            # коротке відео цілком у захисній зоні: одна Pause з м'яким хвостом (з першої появи), не більше
            assert [(p.start, p.duration) for p in auto_fill_profile(prof, 11.0, mode)] == [(2.0, 4.0)]
        else:
            assert all(p.start + p.duration <= 60.0 + 1e-6 for p in pls)
            assert [p.duration for p in pls] == [4.0] * 8 + [2.0]   # 2, 9, … 51, 58: остання обрізана
            assert max(p.start for p in pls) > 45.0                 # Overlay ставиться і в останні 15 с
            assert auto_fill_profile(prof, 11.0, mode)              # коротке відео: Overlay можна
        t = PatternTemplate(mode=mode, start=1.0, interval=5.0, duration=3.0, profile_ids=[prof.id])
        gen = generate(t, 60.0)
        if mode == PAUSE:
            assert all(p.start + p.duration <= 45.0 + 1e-6 for p in gen)
            assert not any(overlaps(a.start, a.duration, [(b.start, b.duration)]) for a, b in zip(gen, gen[1:]))
        else:
            assert all(p.start + p.duration <= 60.0 + 1e-6 for p in gen)
    print("[OK] tail guard: Pause not in the last 15 s, Overlay cut by the end")


def test_pause_tail_and_no_overlap():
    """Баг: хвіст 10 с, відео 23.5 с, Pause 8.1 с з 5 с, пауза між 8 с → було 5.0–13.1 і 13.0–21.1
    (друга налазила на першу і заходила в останні 10 с). Має бути одна поява."""
    import random
    from core.pattern import output_starts
    from core.timing import pause_video_min, set_pause_video_min, set_tail_guard, tail_guard
    old, old_after = tail_guard(), pause_video_min()
    try:
        set_tail_guard(10)
        prof = BannerProfile(name="COLOMBIA", path=BAN, default_duration=8.1, auto_start=5.0, auto_interval=16.0,
                             auto_mode=PAUSE)
        pls = auto_fill_profile(prof, 23.5, PAUSE, max_duration=8.1)
        assert [(p.start, p.duration) for p in pls] == [(5.0, 8.1)], [(p.start, p.duration) for p in pls]
        # розумна пауза не тягне появу раніше (було: паузи мовлення до «старту + пауза між» підтягували назад)
        pls = auto_fill_profile(prof, 60.0, PAUSE, silence_points=[4.0, 20.5, 21.9, 33.0], snap_radius=1.5)
        assert [p.start for p in pls] == [5.0, 28.9], [p.start for p in pls]      # на таймлайні 5 і 37
        # ручне додавання: Pause у хвості — відмова; на іншу Pause — зсув одразу за неї; немає місця — відмова
        assert place_manual(6.0, 8.1, PAUSE, 23.5) is None
        assert place_pause_free(3.0, 2.0, [(5.0, 8.1)], 60.0) == (3.0, 2.0)
        assert place_pause_free(6.0, 2.0, [(5.0, 8.1)], 60.0) == (13.1, 2.0)
        assert place_pause_free(4.0, 2.0, [(5.0, 8.1), (13.1, 3.0)], 60.0) == (16.1, 2.0)
        assert place_pause_free(6.0, 8.1, [(5.0, 8.1)], 23.5) is None
        # інваріант на випадкових довжинах: жодних накладань, Pause закінчується до хвоста, пауза між дотримана
        rnd = random.Random(7)
        for _ in range(400):
            g = rnd.choice([0, 5, 10, 15, 30]); set_tail_guard(g)
            vd = rnd.uniform(3.0, 180.0)
            after = rnd.choice([0, 10, 15, 20]); set_pause_video_min(after)
            step = rnd.uniform(0.5, 40.0); snap = rnd.uniform(0, 3.0)
            pr = BannerProfile(name="R", path=BAN, default_duration=rnd.uniform(0.5, 15.0),
                               auto_start=rnd.uniform(0.0, 20.0), auto_interval=step)
            mode = rnd.choice([PAUSE, OVERLAY])
            sil = sorted(rnd.uniform(0, vd) for _ in range(rnd.randint(0, 30)))
            out = auto_fill_profile(pr, vd, mode, silence_points=sil, snap_radius=snap)
            ts = output_starts(out)
            for a, b, ta, tb in zip(out, out[1:], ts, ts[1:]):
                assert tb >= ta + a.duration + (after if mode == PAUSE else 0) - 0.03, (vd, g, mode, ts)
                assert not overlaps(b.start, b.duration - 0.02, [(a.start, a.duration - 0.02)])
            for j, (p, t_) in enumerate(zip(out, ts)):
                off = (t_ - pr.auto_start) % step         # сітка не «пливе»: пізніше таймінгу не більш як на snap
                assert j == 0 or off <= snap + 0.03 or step - off < 0.03, (p.start, pr.auto_start, step, snap)
                if mode == PAUSE and j > 0:
                    assert p.start <= vd - after + 0.02 and p.start + p.duration <= vd - g + 0.02, (vd, g, after, p.start)
                if mode == PAUSE and len(out) > 1:
                    assert p.start + p.duration <= vd - g + 0.02, (vd, g, p.start, p.duration)
                elif mode == PAUSE:     # єдина Pause: хвіст м'який, але до кінця відео
                    assert p.start + p.duration <= vd + 0.01, (vd, g, p.start, p.duration)
                else:
                    assert p.start + p.duration <= vd + 0.01
    finally:
        set_tail_guard(old); set_pause_video_min(old_after)
    print("[OK] Pause ends before the tail, appearances never overlap (23.5 s / 8.1 s / tail 10 s → one appearance)")


def test_no_banner_loop():
    raw = probe(BAN).duration
    assert abs(clip_play_length(raw) - 3.0) < 0.05
    assert abs(clip_play_length(raw, 0.5, 0.5, 2.0) - 1.0) < 0.05      # обрізка й швидкість
    assert clip_play_length(0.0) is None and clip_play_length(None) is None   # зображення — без обмеження
    prof = BannerProfile(name="L", path=BAN, default_duration=8.0, auto_start=1.0, auto_interval=13.0)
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


def test_short_video_at_least_one_pause():
    """Баг 1.6.3: пачка, коротке відео (23,5 с), хвіст 10 с, Pause 8,1 с з першою появою 7 с не встигала до хвоста
    (7 + 8,1 > 13,5) і відео лишалось без плашки («авто»). «Хоча б одна плашка»: перша Pause зсувається раніше;
    якщо хвіст не лишає місця — одна Pause з м'яким хвостом."""
    from core.timing import set_tail_guard, tail_guard, first_pause_start, pause_too_short
    old = tail_guard()
    try:
        set_tail_guard(10)
        assert first_pause_start(5.0, 8.1, 23.5) == 5.0                 # вміщається — без змін
        assert first_pause_start(7.0, 8.1, 23.5) == 5.4                 # раніше: закінчується рівно до хвоста
        # хвіст не дає жодної Pause → одна Pause з м'яким хвостом: з першої появи або так, щоб закінчилась з відео
        assert first_pause_start(7.0, 8.1, 18.0) == 7.0
        assert first_pause_start(5.0, 8.1, 22.4, guard=15) == 5.0
        assert first_pause_start(5.0, 8.1, 10.0, guard=15) == 1.9
        assert first_pause_start(0.0, 8.1, 8.0) is None and pause_too_short(8.1, 8.0)
        assert not pause_too_short(8.1, 23.5)
        prof = BannerProfile(name="COLOMBIA", path=BAN, default_duration=8.1, auto_start=7.0, auto_interval=16.0,
                             auto_mode=PAUSE)
        pls = auto_fill_profile(prof, 23.5, PAUSE, max_duration=8.1)
        assert [(p.start, p.duration) for p in pls] == [(5.4, 8.1)], [(p.start, p.duration) for p in pls]
        assert [p.start for p in auto_fill_profile(prof, 18.0, PAUSE, max_duration=8.1)] == [7.0]   # лише одна
        set_tail_guard(15)
        prof.auto_start = 5.0
        assert [(p.start, p.duration) for p in auto_fill_profile(prof, 22.4, PAUSE, max_duration=8.1)] == [(5.0, 8.1)]
        assert auto_fill_profile(prof, 8.0, PAUSE, max_duration=8.1) == []        # Pause довша за відео
        # Overlay: 5 і 21 с; від другого лишилось би 2,5 с з 8,1 — менше третини, не ставимо
        assert [(p.start, p.duration) for p in auto_fill_profile(prof, 23.5, OVERLAY, max_duration=8.1)] == [(5.0, 8.1)]
    finally:
        set_tail_guard(old)
    print("[OK] short video: at least one Pause before the tail guard")


def test_fixed_timings():
    """Таймінги: auto_start + i·auto_interval від початку до початку; Overlay до кінця; мінімум відео після Pause."""
    from core.models import remember_use
    from core.pattern import output_starts, planned_times
    from core.timing import cut_by_end, pause_video_min
    assert pause_video_min() == 15.0

    def st(mode, vd, **kw):
        busy = kw.pop("busy", None); sil = kw.pop("sil", None)
        prof = BannerProfile(name="T", path=BAN, **{"auto_start": 5.0, "auto_interval": 10.0, "default_duration": 6.0, **kw})
        pls = auto_fill_profile(prof, vd, mode, silence_points=sil, busy=busy)
        return list(zip(output_starts(pls, busy), [p.duration for p in pls]))      # час готового ролика = таймлайн
    assert st(OVERLAY, 48.0) == [(5, 6), (15, 6), (25, 6), (35, 6), (45, 3)]
    assert st(OVERLAY, 47.0)[-1] == (45, 2) and st(OVERLAY, 46.9)[-1] == (35, 6)      # рівно третина / менше
    # скріншот користувача: відео 20,57 с, плашка 6,62 с на 5 і 20 с — у кінці лишалось 0,57 с
    assert st(OVERLAY, 20.57, auto_interval=15.0, default_duration=6.62) == [(5, 6.62)]
    assert [s for s, _ in st(OVERLAY, 60.0, default_duration=12.0)] == [5, 25, 45]      # зайняті таймінги — пропуск
    assert st(OVERLAY, 60.0, default_duration=12.0)[-1] == (45, 12)
    assert [s for s, _ in st(OVERLAY, 30.0, default_duration=10.0)] == [5, 15, 25]      # впритул — можна
    # Pause: 5–11, далі щонайменше 15 с відео → не раніше 26 → таймінг 35; наприкінці теж 15 с.
    # Секунди — на таймлайні; у часі самого відео це 5, 29, 53 (кожна Pause подовжує ролик на 6 с)
    raw = auto_fill_profile(BannerProfile(name="T", path=BAN, auto_interval=10.0, default_duration=6.0), 75.0, PAUSE)
    assert [p.start for p in raw] == [5, 29, 53]
    assert [s for s, _ in st(PAUSE, 75.0)] == [5, 35, 65]
    assert [s for s, _ in st(PAUSE, 73.9)] == [5, 35]
    assert [s for s, _ in st(PAUSE, 72.0, auto_interval=21.0)] == [5, 26, 47, 68]
    # Pause іншої плашки — той самий мінімум з обох боків
    assert [s for s, _ in st(PAUSE, 102.0, busy=[(29.0, 6.0)])] == [5, 65, 95]        # чужа Pause — на 35
    assert st(PAUSE, 60.0, busy=[(5.0, 6.0)]) == [(35, 6)]
    assert [s for s, _ in st(OVERLAY, 30.0, busy=[(5.0, 6.0)])] == [15, 25]       # 5–11 стоїть чужа Pause; на 35 лишилась би 1 с
    assert st(PAUSE, 90.0, busy=[(5.0, 6.0), (29.0, 6.0)]) == [(65, 6)]
    # розумна пауза зсуває лише одну появу, сітка лишається
    assert [s for s, _ in st(OVERLAY, 30.0, sil=[6.0, 14.5])] == [6, 15, 25]
    # Pause, зсунута на 1 с, відсуває наступну рівно настільки, щоб лишилось 15 с, а не на цілий крок
    assert [s for s, _ in st(PAUSE, 62.0, auto_interval=21.0, sil=[6.0])] == [6, 27, 48]
    prof = BannerProfile(name="T", path=BAN, auto_mode=OVERLAY, auto_interval=10.0)
    assert planned_times(prof, 40.0) == "Появи: 5, 15, 25, 35 с (усього 4)"
    # старі профілі: «пауза між» → крок від початку до початку
    def mig(**kw):
        d = BannerProfile(name="O").to_dict(); d.pop("auto_interval"); d.update(kw)
        return BannerProfile.from_dict(d).auto_interval
    assert mig(default_duration=10.77, auto_mode=OVERLAY, auto_gap_min=10.0, auto_gap_max=12.0) == 21.0
    assert mig(default_duration=8.1, auto_mode=PAUSE, auto_gap_min=8.0) == 24.0         # не менше 15 с відео
    assert BannerProfile.from_dict(BannerProfile(auto_interval=7.5).to_dict()).auto_interval == 7.5
    # обрізана кінцем відео поява не змінює типову тривалість профілю
    pl = Placement(profile_id=prof.id, mode=OVERLAY, start=45.0, duration=3.0)
    remember_use(prof, pl, cut_by_end(pl.start, pl.duration, pl.mode, 48.0))
    assert prof.default_duration == 6.0
    print("[OK] fixed timings, Overlay to the very end, minimum video after Pause, old profiles migrate")


if __name__ == "__main__":
    test_fixed_timings()
    test_preview_matches_export()
    test_tail_guard()
    test_pause_tail_and_no_overlap()
    test_short_video_at_least_one_pause()
    test_no_banner_loop()
    test_old_profile_fields_ignored()
    test_profile_remembers_last_use()
    print("\nALL TIMING TESTS PASSED")
