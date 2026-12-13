"""Спільна математика часу плашок — ОДНА для прев'ю і експорту.

Тут немає Qt і FFmpeg: лише чисті функції. `ui/mw_playback.py` і `core/exporter.py` беруть звідси
тривалість фейдів, анімації й затемнення, межі видимості, захисний «хвіст» відео й максимальну
тривалість плашки (без зациклення). Так прев'ю показує рівно те, що буде в готовому відео.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from .models import PAUSE, PAUSE_VIDEO_MIN_S

TAIL_GUARD_S = 15.0          # типово: в останні 15 с відео не ставимо плашки Pause (Overlay — будь-де, обрізається кінцем відео)
TAIL_GUARD_RANGE = (0.0, 60.0)
MIN_PLACE_DUR = 0.25         # коротша поява не має сенсу
MIN_OVERLAY_SHARE = 1 / 3    # автозаповнення: Overlay, від якого кінець відео лишає менше, не ставимо
SLIDE_ANIMS = ("slide_up", "slide_down", "pop")


# --- фейди, анімація, затемнення ------------------------------------------------------------

@dataclass(frozen=True)
class BannerEnvelope:
    """Часові параметри однієї появи в ЛОКАЛЬНОМУ часі плашки (0 = перший кадр плашки)."""
    duration: float
    fade_in: float           # остаточна тривалість появи (з урахуванням анімації)
    fade_out: float          # остаточна тривалість зникнення
    anim: str
    anim_dur: float          # 0, якщо анімації немає
    dim_fade: float          # плавний вхід/вихід затемнення фону (0 — різко)

    @property
    def fade_out_start(self) -> float:
        return self.duration - self.fade_out


def banner_envelope(duration: float, r: dict) -> BannerEnvelope:
    """r — результат Placement.resolved(profile). Ті самі обмеження, що завжди були в експорті:
    фейд не довший за половину появи, анімація — не довша за D/2.2."""
    D = max(0.0, float(duration))
    anim = r.get("anim_type", "none") or "none"
    ad = min(float(r.get("anim_dur", 0.25) or 0.25), D / 2.2)
    fi = min(max(0.0, float(r.get("fade_in", 0.0) or 0.0)), D / 2)
    fo = min(max(0.0, float(r.get("fade_out", 0.0) or 0.0)), D / 2)
    if anim == "fade" and ad > 0.01:
        fi = max(fi, ad); fo = max(fo, ad)
    elif anim in SLIDE_ANIMS and ad > 0.01:
        fi = max(fi, min(ad, 0.2))
    if not (anim in ("fade", *SLIDE_ANIMS) and ad > 0.01):
        ad = 0.0
    df = min(float(r.get("bg_dim_fade", 0.25) or 0.0), D / 2.2)
    return BannerEnvelope(D, fi, fo, anim, ad, df if df > 0.01 else 0.0)


def banner_opacity(env: BannerEnvelope, local: float) -> float:
    """Непрозорість плашки в локальний момент (як alpha-fade в експорті); поза [0, D] — 0."""
    if local < 0.0 or local > env.duration:
        return 0.0
    op = 1.0
    if env.fade_in > 0:
        op = min(op, local / env.fade_in)
    if env.fade_out > 0:
        op = min(op, (env.duration - local) / env.fade_out)
    return max(0.0, min(1.0, op))


def banner_y_offset(env: BannerEnvelope, local: float) -> float:
    """Зсув по вертикалі (частка висоти кадру) для анімацій slide_up / slide_down / pop."""
    ad = env.anim_dur
    if ad <= 0.01 or local < 0.0 or local >= ad:
        return 0.0
    if env.anim == "slide_up":
        return 0.08 * (1.0 - local / ad) ** 2
    if env.anim == "slide_down":
        return -0.08 * (1.0 - local / ad) ** 2
    if env.anim == "pop":
        return -0.03 * math.sin(local / ad * math.pi)
    return 0.0


def dim_factor(env: BannerEnvelope, local: float) -> float:
    """0..1 — яка частка затемнення фону діє в цей момент."""
    if local < 0.0 or local > env.duration:
        return 0.0
    if env.dim_fade <= 0.0:
        return 1.0
    return max(0.0, min(1.0, local / env.dim_fade, (env.duration - local) / env.dim_fade))


# --- вихідний час (паузи подовжують відео) ----------------------------------------------------

def output_time(source_t: float, pauses: list[tuple[float, float]]) -> float:
    """Час джерела → час готового відео. pauses: [(start, duration)] Pause-появ.
    Пауза в момент s уже «відбулася» для s (як `out_time_of_source` у експорті)."""
    return source_t + sum(d for s, d in pauses if s <= source_t + 1e-9)


def _pause_order(pauses: list[tuple[float, float]]) -> list[int]:
    return sorted(range(len(pauses)), key=lambda k: (pauses[k][0], k))


def pause_windows(pauses: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """[початок, кінець) «застиглого кадру» кожної Pause у вихідному часі — в порядку `pauses`.
    Пауза в момент s стоїть після всіх пауз, що почались раніше (як сегменти в експорті)."""
    res: list[tuple[float, float]] = [(0.0, 0.0)] * len(pauses)
    shift = 0.0
    for i in _pause_order(pauses):
        s, d = pauses[i]
        res[i] = (s + shift, s + shift + d)
        shift += d
    return res


def output_duration(video_duration: float, pauses: list[tuple[float, float]]) -> float:
    """Довжина готового відео: відео + усі паузи."""
    return video_duration + sum(d for _, d in pauses)


def source_at(out_t: float, pauses: list[tuple[float, float]]) -> tuple[float, int | None, float]:
    """Вихідний час → (час джерела, індекс Pause в `pauses` або None, скільки секунд пауза вже йде).
    Усередині паузи відео стоїть на кадрі її початку. Обернена до `output_time` поза паузами."""
    shift = 0.0
    for i in _pause_order(pauses):
        s, d = pauses[i]
        a = s + shift
        if out_t < a - 1e-9:
            break
        if out_t < a + d - 1e-9:
            return s, i, out_t - a
        shift += d
    return out_t - shift, None, 0.0


@dataclass(frozen=True)
class OutSegment:
    """Відрізок доріжки відео у вихідному часі: kind = "video" (іде відео) або "frozen" (Pause, кадр стоїть)."""
    kind: str
    out_a: float
    out_b: float
    src_a: float                  # час джерела на початку відрізка
    pause: int | None = None      # індекс Pause в `pauses` для "frozen"


def output_segments(video_duration: float, pauses: list[tuple[float, float]]) -> list[OutSegment]:
    """Доріжка відео в часі готового ролика: відео розрізане на кожній Pause, між шматками — застиглий кадр."""
    segs: list[OutSegment] = []
    shift = prev = 0.0
    for i in _pause_order(pauses):
        s, d = pauses[i]
        s = min(max(s, prev), video_duration)
        if s > prev + 1e-9:
            segs.append(OutSegment("video", prev + shift, s + shift, prev))
        segs.append(OutSegment("frozen", s + shift, s + shift + d, s, i))
        shift += d
        prev = s
    if video_duration > prev + 1e-9 or not segs:
        segs.append(OutSegment("video", prev + shift, video_duration + shift, prev))
    return segs


def visible_window(out_start: float, duration: float) -> tuple[float, float]:
    """[початок, кінець) видимості плашки у вихідному часі."""
    return out_start, out_start + max(0.0, duration)


# --- тривалість плашки = не довше за сам кліп ----------------------------------------------

def clip_play_length(raw_duration: float | None, trim_start: float = 0.0, trim_end: float = 0.0,
                     speed: float = 1.0) -> float | None:
    """Скільки секунд плашка може йти без зациклення (з обрізкою і швидкістю).
    None — тривалості немає (статичне зображення): обмеження не застосовується."""
    if raw_duration is None or raw_duration <= 0.05 or raw_duration >= 35999.0:
        return None
    spd = max(0.25, min(4.0, float(speed or 1.0)))
    eff = (raw_duration - max(0.0, trim_start) - max(0.0, trim_end)) / spd
    return max(0.2, round(eff, 2))


def clamp_duration(duration: float, max_len: float | None) -> float:
    return duration if max_len is None else min(duration, max_len)


# --- захисний хвіст відео -----------------------------------------------------------------
# Довжину хвоста задає користувач (Налаштування → Плашки, core/settings.py → tail_guard_s): GUI викликає
# set_tail_guard() під час запуску й після «Застосувати». Функції нижче без явного `guard` беруть це значення,
# тож прев'ю, автозаповнення, пачка й експорт рахують однаково.
_tail_guard = TAIL_GUARD_S


def set_tail_guard(seconds: float) -> None:
    global _tail_guard
    lo, hi = TAIL_GUARD_RANGE
    _tail_guard = min(hi, max(lo, float(seconds)))


def tail_guard() -> float:
    """Поточна довжина захисного хвоста для Pause, с."""
    return _tail_guard


# Скільки відео має йти після кінця Pause до наступної Pause і до кінця відео (автозаповнення, пачка, шаблони).
# Рахується від кінця плашки в готовому ролику (як видно на таймлайні). Налаштування → Плашки (pause_video_min_s).
_pause_video_min = PAUSE_VIDEO_MIN_S


def set_pause_video_min(seconds: float) -> None:
    global _pause_video_min
    lo, hi = TAIL_GUARD_RANGE
    _pause_video_min = min(hi, max(lo, float(seconds)))


def pause_video_min() -> float:
    return _pause_video_min


def min_out_gap(duration: float, mode: str) -> float:
    """Найменша відстань від початку появи до початку наступної в часі готового ролика: поява не накладається
    на попередню, а після кінця Pause ще pause_video_min() секунд іде відео (і не менше за саму Pause —
    так само їх розділяє `overlaps` у часі джерела)."""
    return duration + (max(_pause_video_min, duration) if mode == PAUSE else 0.0)


def pause_spacing_ok(start: float, duration: float, others) -> bool:
    """Чи є між цією Pause і кожною з others = [(start, duration), …] (час джерела) щонайменше pause_video_min() с
    відео. Під час Pause відео стоїть, тож відстань між їх початками в часі джерела — це і є відео між ними."""
    return all(start >= s + max(_pause_video_min, d) - 0.011 or s >= start + max(_pause_video_min, duration) - 0.011
               for s, d in others)


def tail_guard_start(video_duration: float, guard: float | None = None) -> float:
    """Найпізніший допустимий момент: усе, що після нього, — заборонена зона."""
    return max(0.0, video_duration - (_tail_guard if guard is None else guard))


def fit_before_tail(start: float, duration: float, mode: str, video_duration: float,
                    guard: float | None = None) -> float | None:
    """Чи можна поставити появу саме тут (автозаповнення, шаблони, пачка): її тривалість або None — пропустити.
    Pause — уся поява, як її видно на таймлайні (start … start + duration), має закінчитися до останніх
    `guard` секунд відео: не починатися й не заходити в захисний хвіст.
    Overlay іде поверх відео до самого кінця: якщо не вистачає місця, обрізається кінцем відео
    (повертаємо скорочену тривалість). None — лишається менше MIN_PLACE_DUR."""
    if mode == PAUSE:
        if start < -1e-6 or start + duration > tail_guard_start(video_duration, guard) + 1e-6:
            return None
        return duration
    if start < -1e-6 or duration <= 0 or video_duration - start < min(duration, MIN_PLACE_DUR) - 1e-6:
        return None
    return trim_to_end(start, duration, video_duration)


def trim_to_end(start: float, duration: float, video_duration: float) -> float:
    """Тривалість Overlay, обрізана кінцем відео."""
    return duration if start + duration <= video_duration + 1e-3 else round(video_duration - start, 2)


def overlay_worth(fitted: float, duration: float) -> bool:
    """Чи варто ставити обрізаний кінцем відео Overlay (автозаповнення, пачка): має програтись хоча б третина."""
    return fitted >= duration * MIN_OVERLAY_SHARE - 0.01


def cut_by_end(start: float, duration: float, mode: str, video_duration: float) -> bool:
    """Overlay закінчується рівно з відео (міг бути обрізаний): його тривалість не беремо за типову."""
    return mode != PAUSE and video_duration > 0 and start + duration >= video_duration - 0.02


def first_pause_start(start: float, duration: float, video_duration: float,
                      guard: float | None = None) -> float | None:
    """«Хоча б одна плашка» (автозаповнення, пачка, експорт): початок ПЕРШОЇ Pause на відео.
    1) вміщається за звичайною першою появою — без змін;
    2) інакше зсуваємо раніше, щоб закінчилась рівно до захисного хвоста (не раніше 0 с);
    3) якщо й так не вміщається (коротке відео) — хвіст для цієї ОДНІЄЇ появи м'який: перша поява, якщо Pause
       закінчується до кінця відео, інакше якомога раніше, щоб закінчилась з відео.
    None — Pause довша за саме відео."""
    if fit_before_tail(start, duration, PAUSE, video_duration, guard) is not None:
        return start
    s = round(tail_guard_start(video_duration, guard) - duration, 2)
    if 0 <= s < start:
        return s
    if pause_too_short(duration, video_duration):
        return None
    return max(0.0, min(start, round(video_duration - duration, 2)))


def pause_too_short(duration: float, video_duration: float) -> bool:
    """Відео закоротке для Pause такої тривалості: Pause довша за саме відео."""
    return duration > video_duration + 1e-6


def place_manual(start: float, duration: float, mode: str, video_duration: float,
                 guard: float | None = None) -> tuple[float, float] | None:
    """Ручне додавання / вставка / дублювання / перетягування з бібліотеки: (start, duration) або None — відмова.
    Pause — як fit_before_tail. Overlay лишається на своєму місці й обрізається кінцем відео."""
    if mode == PAUSE:
        return (start, duration) if fit_before_tail(start, duration, mode, video_duration, guard) is not None else None
    if duration <= 0 or video_duration < MIN_PLACE_DUR:
        return None
    s = max(0.0, min(start, latest_start(duration, mode, video_duration)))
    return s, trim_to_end(s, duration, video_duration)


def latest_start(duration: float, mode: str, video_duration: float, guard: float | None = None) -> float:
    """Найпізніший початок появи (перетягування на таймлайні): Pause — щоб закінчилась до захисного хвоста,
    Overlay — щоб до кінця відео лишилось хоч MIN_PLACE_DUR (решту обріже кінець відео)."""
    if mode == PAUSE:
        return max(0.0, round(tail_guard_start(video_duration, guard) - duration, 2))
    return max(0.0, round(video_duration - min(duration, MIN_PLACE_DUR), 2))


def overlaps(start: float, duration: float, others) -> bool:
    """Чи перетинається відрізок [start, start + duration) з будь-яким із others = [(start, duration), …]."""
    end = start + duration
    return any(start < s + d - 1e-6 and s < end - 1e-6 for s, d in others)


def place_pause_free(start: float, duration: float, others, video_duration: float,
                     guard: float | None = None) -> tuple[float, float] | None:
    """Ручне додавання / вставка Pause: не накладатися на інші Pause (others = [(start, duration), …]) —
    зсуваємо пізніше, одразу після тієї, на яку налізла; і не заходити в захисний хвіст. None — відмова."""
    s = max(0.0, start)
    for _ in range(len(others) + 1):
        hit = [(o_s, o_d) for o_s, o_d in others if s < o_s + o_d - 1e-6 and o_s < s + duration - 1e-6]
        if not hit:
            break
        s = round(max(o_s + o_d for o_s, o_d in hit), 2)
    else:
        return None
    if fit_before_tail(s, duration, PAUSE, video_duration, guard) is None:
        return None
    return s, duration
