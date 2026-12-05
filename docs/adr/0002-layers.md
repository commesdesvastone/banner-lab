# 0002. Шари core / ui і правила залежностей

- Статус: Прийнято
- Дата: 2026-12-05

## Контекст
Логіка експорту має тестуватись без вікна, а UI — не блокуватись довгими операціями. Частина правил уже в CLAUDE.md.

## Рішення
```
main.py → ui/ → core/ → FFmpeg (subprocess)
```
1. `core/` не імпортує PySide6 і `ui/`. Тут моделі, формати файлів, FFmpeg-графи, пачка, оновлення.
2. FFmpeg/FFprobe запускає лише `core/` (`find_tool`, `run_cmd`). `ui/` викликає функцію з `core/`.
3. Довгі операції — у фоновому потоці (`threading` у core, `QThread`/сигнали в ui). UI змінюється лише з GUI-потоку.
4. Стан проєкту — у моделях `core/models.py`; віджети не тримають власну копію даних.
5. Формати `library.json` / `.bsproj` змінюються лише з міграцією (поле `version`) і тестом на відкриття старого файлу.
6. Прев'ю = експорт: ключ у прев'ю бере кадри з `core/keycache.py` (той самий фільтр, що в експорті).

Перевіряє `tests/test_architecture.py` (пп. 1–2, а також: `preview.py`/`timeline.py` не звертаються до головного вікна) і хук `pre_guard.py` (п. 1).

## Відомий борг
- `ui/common.py` (`ProfileListWidget`) і `ui/start_panel.py` ще звертаються до `self.win.*` — перевести на `EditorContext`/сигнали.
- Повний `ProjectController` (`docs/tasks/01_refactor_main_window.md`) — `EditorContext` стане обгорткою над ним.

Закрито 2026-12-05: FFmpeg з `ui/dialogs.py` перенесено в `core/keycache.py::grab_keyed_frame`;
`ui/dialogs.py` розбито на пакет `ui/dialogs/`; `preview.py`/`timeline.py` працюють через
`ui/editor_api.py` (`EditorContext` — читання, `EditorBus` і сигнали віджетів — дії). Перевіряє `tests/test_architecture.py`.

## Наслідки
Нове порушення валить тести. Борг зменшується лише окремими кроками з пунктом у CHANGELOG.
