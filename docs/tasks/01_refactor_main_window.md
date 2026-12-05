# Завдання 01 — розбити `ui/main_window.py` на модулі  ·  модель: **Opus для плану → Sonnet для перенесення**

`main_window.py` має ~1750 рядків: відтворення, інспектор, бібліотека, черга, проєкт, експорт, оновлення — в одному класі.
Мета: зрозумілі модулі, які можна правити окремо, **без зміни поведінки**. Це підготовка до редизайну (завдання 02).

## Порядок роботи
1. (`/model opus`) Прочитай `main_window.py` частинами, склади план перенесення, покажи мені і чекай «так».
2. (`/model sonnet`) Переносити по ОДНОМУ модулю. Після кожного: `/check`, запуск програми, ручна перевірка
   зачепленого сценарію, коміт `refactor: <модуль>`.

## Цільова структура (орієнтир, уточни в плані)
| Модуль | Що переїжджає |
|---|---|
| `ui/project_controller.py` — `ProjectController(QObject)` | `project`, `library`, `selected_id`, `current_profile_id`, undo/redo (`push_undo`, `undo`, `redo`), copy/paste, `placement_by_id`, `profile_of`, `mark_dirty`, `snapshot`, save/open проєкту. Сигнали: `projectChanged`, `selectionChanged`, `profilesChanged`, `dirtyChanged`. |
| `ui/playback.py` — `PlaybackEngine(QObject)` | головний плеєр, проксі (`apply_main_source`, `on_proxy_ready`, `on_fast_toggled`), `toggle_play`, `seek`, `tick`, pause-логіка (`start_pause`/`end_pause`/`stop_pause`), шари (`layer_for`, `update_layers`). Сигнал `positionChanged(float)`. |
| `ui/inspector.py` — `InspectorPanel(QWidget)` | `build_inspector`, `refresh_inspector`, `set_placement_attr`, `set_scoped`, `set_profile_attr`, хромакей (піпетка, reset, ШІ-фон), редактор обрізки. |
| `ui/library_panel.py` | `ProfileListWidget`, `refresh_profiles`, контекстне меню, new/rename/duplicate/delete профілю, drop плашок. |
| `ui/video_queue.py` | пачка відео: `set_video_queue`, `step_queue`, `clear_queue`, `_refresh_queue_ui`, `_queue_placements`. |
| `ui/widgets/drop_overlay.py` | `VideoDropOverlay`. |
| `ui/actions.py` | експорт одного/пачки (`export_video`, `batch_export`), оновлення (`check_updates_silent`, `open_updater`). |
| `ui/main_window.py` | лише складання вікна, шорткати, `closeEvent`, `showEvent`. **Ціль: < 400 рядків.** |

Компоненти спілкуються через `ProjectController` і сигнали, а не через `self.win.<будь-що>`.
`BannerLayer`/`BannerItem` у `preview.py` зараз звертаються до `win` — заміни на явний інтерфейс
(`controller`, `video_size()`, `eyedrop`) або передай вузький об'єкт-адаптер.

## Видалити мертвий код
- Пресети позицій 3×3: `_refresh_pos_buttons` (одразу `return`), `on_pos_preset_*`, `apply_position_preset`, `DEFAULT_POS_PRESETS`
  — **але** поле `pos_presets` у моделі залишити (сумісність `library.json`).
- `_safe_filename`, `_unique_out_path` у main_window (є в `core/batch.py`).
- Невикористані імпорти й діалоги: перевір `PatternDialog`, `ExportOptionsDialog`, `available_encoders` — якщо не викликаються, прибрати.
- `if not playing and not self.pause_ctx and False:` у `tick`.

## Критерії готовності
- `/check` — усе OK; `main_window.py` < 400 рядків.
- Вручну працює: відкриття відео/пачки, додавання/автозаповнення плашок, таймлайн (тягнути, розтягувати, копіювати/вставляти,
  undo/redo), інспектор (обидва режими «профіль / лише ця поява»), піпетка, Pause у прев'ю, компактний режим, експорт, оновлення.
- Старі `library.json` і `.bsproj` відкриваються.
