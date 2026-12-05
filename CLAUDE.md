# BANNER LAB — правила проєкту для Claude Code

Desktop-програма для Windows (PySide6 + FFmpeg): вставляє відеоплашки з зеленим фоном у вертикальні ролики
(режими Pause / Overlay), прев'ю 9:16, таймлайн, експорт MP4, пакетна обробка.
Мова інтерфейсу, коментарів і повідомлень — **українська**.

## Команди
- Запуск: `.venv\Scripts\python.exe main.py` (або `python main.py` в активному venv)
- Усі тести (запускати після КОЖНОЇ зміни): `python tests/run_all.py` (швидко, без довгих: `--quick`)
- Еталони експорту: `python tests/test_export_regress.py`; оновити лише свідомо: `--update` (+ рядок у CHANGELOG)
- Лінт і типи: `ruff check .` і `mypy` (налаштування в `pyproject.toml`; залежності — `requirements-dev.txt`)
- Швидкість прев'ю на довгому відео: `python tools/bench_preview.py --minutes 30`
- Журнал користувача: `%APPDATA%\BannerStudio\logs\bannerlab.log` (`core/applog.py`; у модулях `_log = get_logger(__name__)`)
- CI: `.github/workflows/tests.yml` (Windows, кожен пуш)
- Швидка перевірка: `/check` (див. `.claude/commands/check.md`)
- FFmpeg: `bin\ffmpeg.exe`, `bin\ffprobe.exe` (ставить INSTALL.bat)

## Реліз
- Інсталятор збирає GitHub Actions (`.github/workflows/release.yml`) за тегом `vX.Y.Z` або кнопкою «Run workflow».
- Версія в `core/updater.py::_BASE_VERSION` підставляється з тегу.

## Архітектура
- `core/` — БЕЗ Qt. Моделі (`models.py`), бібліотека (`store.py`), автошаблони (`pattern.py`),
  експорт (`exporter.py`: `build_plan`, `export_one` = Smart Copy + HW decode + відкати), пачка (`batch.py`),
  обрізка полів плашки (`bbox.py`), кадри для прев'ю (`keycache.py`, дисковий кеш), журнал (`applog.py`), ключ (`chroma.py`), оновлення (`updater.py`), перевірка перед експортом (`checks.py`), автозбереження (`autosave.py`).
- `ui/` — PySide6. `main_window.py` (складання вікна) + міксини `mw_build/library/queue/project/playback/inspector/actions.py`,
  `export_dialog.py`, `start_panel.py`, `theme.py` (токени і QSS), `common.py`,
  `preview.py` (сцена, шари плашок, `ClipCache`), `timeline.py`, `editor_api.py` (`EditorContext` + `EditorBus`: єдиний зв'язок прев'ю/таймлайна з вікном),
  `dialogs/` (пакет: `autofill`, `jobs`, `notify`, `banner_editor`, `update`, `placement`), `winnative.py` (DWM, панель задач).
- Дизайн-макети редизайну: `docs/design/*.dc.html` — код макетів (в браузері окремо не рендеряться; кольори/розміри брати з inline-стилів).

## Архітектурні рішення
- Чинні рішення — `docs/adr/` (0001 стек, 0002 шари core/ui і відомий борг, 0003 журнал/кеш/перевірки якості). Не суперечити їм без нового ADR.
- Велика зміна (нова функція, рефакторинг, формат, потоки) — спершу скіл `architect` (план → «так» → код).
- Перед комітом помітних змін — скіл `arch-review`; нове рішення, яке важко відкотити, — скіл `adr`.

## Непорушні правила
1. **Прев'ю = експорт.** Ключ у прев'ю береться з `core/keycache.py` (той самий фільтр FFmpeg, що в експорті).
   Не повертати numpy-хромакей як основний шлях.
2. **Якість експорту не знижувати.** Будь-яка зміна в `exporter.py` має пройти `tests/test_pipeline.py`
   (попіксельна ідентичність обрізки, синхрон звуку Smart Copy, кількість кадрів).
3. `core/` не імпортує PySide6. Довгі операції — у фоновому потоці; UI оновлювати лише з GUI-потоку (сигнали).
4. Після змін в `ui/` — **запусти програму** і перевір руками сценарій, який змінював. Скріншот/опис результату — у відповідь.
5. Не змінювати формат `library.json` і `.bsproj` без міграції (старі файли користувачів мають відкриватись).
6. Невеликі коміти, по одному логічному кроку; перед комітом — тести.

## Економія ліміту (вибір моделі через `/model`)
- **Sonnet** — за замовчуванням: перенесення коду, верстка за макетом, дрібні правки, тексти, тести.
- **Opus** — лише для: плану великого рефакторингу, складних багів (синхрон, потоки, FFmpeg-графи), продуктивності.
- **Haiku** — перейменування, переклад рядків, шаблонний код, оновлення README/CHANGELOG.
- Не читати великі файли цілком без потреби: шукати через grep, читати потрібні діапазони рядків.
