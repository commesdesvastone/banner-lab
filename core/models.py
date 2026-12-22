"""Моделі даних: профіль банера, поява (placement), проєкт."""
from __future__ import annotations
import json
import math
import uuid
from dataclasses import dataclass, field, asdict, fields
from . import fsutil

PAUSE, OVERLAY = "pause", "overlay"
PAUSE_VIDEO_MIN_S = 15.0     # типово: стільки секунд відео йде після кінця Pause до наступної Pause / кінця відео


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def _from(cls, d: dict):
    # невідомі (застарілі) ключі ігноруємо: старі library.json / .bsproj відкриваються як раніше
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class BannerProfile:
    name: str = "Banner"
    path: str = ""
    id: str = field(default_factory=new_id)
    key_enabled: bool = True
    key_color: str = "#00FF00"
    intensity: int = 34          # 0..100
    shadows: int = 0             # 0..100
    scale: float = 0.30          # ширина банера як частка ширини кадру
    cx: float = 0.5              # центр, частка ширини кадру
    cy: float = 0.5              # центр, частка висоти кадру
    rotation: float = 0.0        # градуси
    fade_in: float = 0.0
    fade_out: float = 0.0
    default_duration: float = 6.0
    auto_start: float = 5.0      # перша поява на відео (с)
    auto_interval: float = 10.0  # крок таймінгів (с): появи на auto_start + i·auto_interval, від початку до початку
    auto_mode: str = PAUSE       # режим автозаповнення для профілю
    auto_smart_pause: bool = True    # діалог «Додати на відео»: розумна пауза (у проміжки мовлення)
    auto_snap_radius: float = 1.5    # ± с для розумної паузи
    auto_replace: bool = True        # замінити попередні появи цього профілю
    pos_presets: list = field(default_factory=list)  # власні пресети позицій [[cx, cy, scale?], ...]
    trim_start: float = 0.0      # обрізати початок плашки (с)
    trim_end: float = 0.0        # обрізати кінець плашки (с)
    speed: float = 1.0           # швидкість відтворення плашки (0.25..4.0)
    anim_type: str = 'none'      # 'none' | 'fade' | 'slide_up' | 'pop'
    anim_dur: float = 0.25       # тривалість анімації (с)
    bg_dim: int = 0              # затемнення основного відео під час плашки (0..80%)
    bg_dim_fade: float = 0.25    # плавний перехід затемнення (с)
    bg_zoom: bool = False        # плавний мікро-зум фону під час Pause
    bg_zoom_pct: float = 4.0     # сила мікро-зуму (%)
    # з якими налаштуваннями поява цього профілю була востаннє (позиція, розмір, ефекти; ключі — REMEMBER_KEYS).
    # Нові появи (скидання з бібліотеки, «Додати на відео», автозаповнення вручну) беруть їх звідси.
    # Старі library.json без цього поля відкриваються з {} — тобто зі значеннями самого профілю.
    last_used: dict = field(default_factory=dict)

    def to_dict(self): return asdict(self)
    @staticmethod
    def from_dict(d):
        if "auto_interval" not in d:       # до 1.7: «пауза між» від кінця появи (auto_gap_min/max) → крок таймінгів
            gap = float(d.get("auto_gap_min", 10.0))
            if d.get("auto_mode", PAUSE) == PAUSE:
                gap = max(gap, PAUSE_VIDEO_MIN_S)
            d = {**d, "auto_interval": float(math.ceil(float(d.get("default_duration", 6.0)) + gap - 1e-6))}
        return _from(BannerProfile, d)


@dataclass
class Placement:
    """Одна поява банера. Поля, що дорівнюють None, беруться з профілю."""
    profile_id: str = ""
    mode: str = PAUSE            # "pause" | "overlay"
    start: float = 0.0           # секунда ВИХІДНОГО відео (часу джерела)
    duration: float = 5.0
    id: str = field(default_factory=new_id)
    cx: float | None = None
    cy: float | None = None
    scale: float | None = None
    rotation: float | None = None
    fade_in: float | None = None
    fade_out: float | None = None
    audio: bool | None = None  # None: pause -> True, overlay -> False
    trim_start: float | None = None
    trim_end: float | None = None
    speed: float | None = None
    anim_type: str | None = None
    anim_dur: float | None = None
    bg_dim: int | None = None
    bg_dim_fade: float | None = None
    bg_zoom: bool | None = None
    bg_zoom_pct: float | None = None

    @property
    def plays_audio(self) -> bool:
        return self.audio if self.audio is not None else self.mode == PAUSE

    def resolved(self, p: BannerProfile) -> dict:
        g = lambda v, dv: dv if v is None else v
        return dict(cx=g(self.cx, p.cx), cy=g(self.cy, p.cy), scale=g(self.scale, p.scale),
                    rotation=g(self.rotation, p.rotation), fade_in=g(self.fade_in, p.fade_in),
                    fade_out=g(self.fade_out, p.fade_out),
                    trim_start=g(self.trim_start, p.trim_start),
                    trim_end=g(self.trim_end, p.trim_end),
                    speed=g(self.speed, p.speed),
                    anim_type=g(self.anim_type, p.anim_type),
                    anim_dur=g(self.anim_dur, p.anim_dur),
                    bg_dim=g(self.bg_dim, p.bg_dim),
                    bg_dim_fade=g(self.bg_dim_fade, p.bg_dim_fade),
                    bg_zoom=g(self.bg_zoom, p.bg_zoom),
                    bg_zoom_pct=g(self.bg_zoom_pct, p.bg_zoom_pct))

    def to_dict(self): return asdict(self)
    @staticmethod
    def from_dict(d): return _from(Placement, d)


# поля появи, які профіль запам'ятовує з останнього використання (обрізка/швидкість — властивість кліпу, не появи)
REMEMBER_KEYS = ("cx", "cy", "scale", "rotation", "fade_in", "fade_out", "anim_type", "anim_dur",
                 "bg_dim", "bg_dim_fade", "bg_zoom", "bg_zoom_pct", "audio")


def remember_use(prof: BannerProfile, pl: Placement, cut_by_end: bool = False) -> bool:
    """Запам'ятати в профілі налаштування появи (позиція, розмір, ефекти, режим, тривалість).
    cut_by_end — поява обрізана кінцем відео (timing.cut_by_end): її коротка тривалість не стає типовою.
    Повертає True, якщо щось змінилось (тоді library.json варто зберегти)."""
    r = pl.resolved(prof)
    r["audio"] = pl.audio
    lu = {k: r[k] for k in REMEMBER_KEYS if r.get(k) is not None}
    dur = prof.default_duration if cut_by_end else round(float(pl.duration), 2)
    changed = lu != prof.last_used or prof.auto_mode != pl.mode or abs(prof.default_duration - dur) > 1e-6
    prof.last_used = lu
    prof.auto_mode = pl.mode
    prof.default_duration = dur
    return changed


def placement_from_profile(prof: BannerProfile, start: float, duration: float, mode: str | None = None) -> Placement:
    """Нова поява з останніми налаштуваннями профілю. Поле, що збігається зі значенням профілю, лишається None
    (успадковується — зміни «для всіх» його зачеплять); відмінне — стає власним значенням появи."""
    pl = Placement(profile_id=prof.id, mode=mode or prof.auto_mode, start=start, duration=duration)
    for k, v in (prof.last_used or {}).items():
        if k in REMEMBER_KEYS and v is not None and v != getattr(prof, k, None):
            setattr(pl, k, v)
    return pl


@dataclass
class PatternTemplate:
    name: str = "Шаблон"
    mode: str = OVERLAY
    start: float = 5.0           # секунди або % (якщо timing_mode == "percent")
    interval: float = 10.0       # секунди або % (якщо timing_mode == "percent")
    duration: float = 5.0
    profile_ids: list = field(default_factory=list)  # чергуються по колу
    fade_in: float = 0.0
    fade_out: float = 0.0
    timing_mode: str = "seconds" # "seconds" | "percent"
    end_margin: float = 0.0      # відступ від кінця відео (с)
    clamp_to_end: bool = True    # не виходити за межі кінця відео

    def to_dict(self): return asdict(self)
    @staticmethod
    def from_dict(d): return _from(PatternTemplate, d)


@dataclass
class Project:
    video_path: str = ""
    placements: list = field(default_factory=list)   # list[Placement]
    profiles: dict = field(default_factory=dict)     # id -> BannerProfile (знімок для переносимості)

    def to_json(self) -> str:
        return json.dumps({
            "version": 1, "video_path": self.video_path,
            "placements": [p.to_dict() for p in self.placements],
            "profiles": {k: v.to_dict() for k, v in self.profiles.items()},
        }, ensure_ascii=False, indent=2)

    @staticmethod
    def from_json(s: str) -> Project:
        d = json.loads(s)
        return Project(
            video_path=d.get("video_path", ""),
            placements=[Placement.from_dict(x) for x in d.get("placements", [])],
            profiles={k: BannerProfile.from_dict(v) for k, v in d.get("profiles", {}).items()},
        )

    def save(self, path):
        """Атомарно: збій посеред запису (місце на диску, живлення) не псує попередню версію проєкту.
        OSError — не вдалося зберегти (причина в журналі)."""
        if not fsutil.write_text(path, self.to_json()):
            raise OSError("файл або папка недоступні для запису")

    @staticmethod
    def load(path):
        with open(path, encoding="utf-8") as fh:
            return Project.from_json(fh.read())
