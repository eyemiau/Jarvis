# JARVIS — Development progress

Последнее обновление: 2026-11-20. Bootstrap проверен на нативной Windows и принят владельцем после ручного запуска.

- Current milestone: M0.1 (Foundation).
- Last completed task: M0.1-02 — Qt + Windows technical spike (Accepted).
- Next: M0.1-03 — план на согласовании, реализация не начата.
- Environment: Windows x64 10.0.26200.0, CPython 3.14.10, uv 0.13.9, Git 2.55.0.windows.5, PySide6 Essentials и Qt 6.12.0, SQLite 3.53.1, pytest 9.2.0, Ruff 0.17.6.

## M0.1-01 — Bootstrap

- Созданы `pyproject.toml`, `.python-version`, `uv.lock`, `src/jarvis/__init__.py`, `src/jarvis/__main__.py` и `tests/test_bootstrap.py`. Отдельно внесены согласованные уточнения в `START_HERE.md`, `ROADMAP.md`, `DECISIONS.md` и `UI_SPEC.md`.
- Переносимые uv и Python размещены в `.local-data/bootstrap` без системной установки. Сетевой доступ для загрузки инструментов и пакетов потребовал разрешения. Первый переход с полного PySide6 на PySide6 Essentials в существующей среде привёл к ошибке загрузки QtCore. Переустановка Essentials исправила её, затем чистая среда из итогового lock-файла прошла все проверки. Ruff исключает `.local-data` с кэшем и переносимыми инструментами.
- **Passed.** `uv sync --locked --offline` установил 10 пакетов в новую среду из локального кэша. `uv run --locked --offline python -m jarvis` вывел `JARVIS bootstrap ready.` и завершился с кодом 0.
- **Passed.** Нативные импорты `QtCore`, `QtQml`, `QtQuick`, `QtWidgets` и запрос SQLite к базе в памяти. [SQLite 3.53.1 включает исправление WAL-reset](https://sqlite.org/releaselog/3_53_1.html).
- **Passed.** `uv run --locked --offline pytest` — 1 passed. `uv run --locked --offline ruff check .` и `uv run --locked --offline ruff format --check .` — код завершения 0.
- **Accepted, 2026-11-20.** Владелец подтвердил успешный ручной запуск и соответствие результата ожиданиям.
- Начальный коммит с реализацией Bootstrap — `ab360e1210505937471a8896347b76643a61a651` (`Initialize JARVIS specification and bootstrap`).
- **Not run.** QML-окно, трей, адаптер Windows, дисковый WAL и проверки реальной истории относятся к следующим задачам. В Bootstrap нет мониторинга, интерфейса, сессий, БД истории или автозапуска.

Ручной запуск в PowerShell из корня на этом ПК:

```powershell
.\.venv\Scripts\python.exe -m jarvis
$LASTEXITCODE
```

Ожидаются строка `JARVIS bootstrap ready.` и код `0`. При наличии uv в PATH среду можно подготовить командами `uv sync --locked` и `uv run --locked python -m jarvis`.

## M0.1-02 — Qt + Windows technical spike

- **Review, 2026-11-20.** Реализован запуск `python -m jarvis --ui-spike` с нативным треем, ленивой загрузкой QML и отдельным Windows-потоком. Базовый запуск без флага сохранён. Последний коммит при проверке — `ab360e1`.
- **Passed.** `python -m pytest -q` — 9 passed на Windows x64. Проверены загрузка QML из другой рабочей папки, ошибка загрузки, обмен сигналами QML/Python, доставка синтетических сообщений по порядку, тайм-ауты готовности и остановки, повторная остановка и выход при недоступном трее.
- **Passed.** Нативный Qt-бэкенд Windows подтвердил доступность трея. Автоматический тест вызвал реальные Qt-действия меню, открыл, скрыл и повторно открыл то же окно, затем проверил выход и остановку потока при открытом и скрытом окне. Два процесса одновременно сообщили о видимом значке трея и штатно завершились. Ограничение single-instance остаётся открытым.
- **Passed.** `ruff check .`, `ruff format --check .`, `git diff --check`. В wheel, собранном через `uv build --wheel --offline`, присутствует `jarvis/ui/Main.qml`.
- **Пробные замеры.** Медианы трёх двухсекундных выборок до загрузки QML и после скрытия загруженного окна. Working set 52,70 → 87,97 МиБ, private bytes 32,08 → 51,86 МиБ. Изменение процессорного времени за эти интервалы оказалось ниже разрешения замера. Вызов первого открытия занял 417 мс, повторного — 4,86 мс, остановка после действия «Выход» до возврата из `run()` — 0,87 мс. Время открытия измерено до возврата Qt-действия. Время до первого отрисованного кадра и длительный протокол с трекером остаются отдельными проверками.
- **Not run.** Визуальная проверка значка и физический щелчок в меню трея. Автоматические тесты использовали Qt-действия в нативной Windows-сессии. Реальные события активности остаются за M0.1-04. Файлы истории в тестовых рабочих папках не создавались.
- **Исправление после ручной проверки.** При выходе из трея привязка `Main.qml` ещё могла вычисляться после уничтожения `SpikeBridge`. Движок удерживался дольше bridge, и обращение к `spikeBridge.eventText` при значении `null` вызывало QML `TypeError`, хотя приложение возвращало код 0. После остановки Windows-потока движок и принадлежащие ему QML-объекты теперь уничтожаются явно в главном потоке, пока bridge ещё жив.
- **Регрессия проверена на нативной Windows.** До исправления тесты с открытым и скрытым окном воспроизвели тот же `TypeError`. После исправления в обоих сценариях процесс завершился с кодом 0 в пределах тайм-аута, Windows-поток остановился, движок и корневой QML-объект были уничтожены, а Qt не сообщил о `TypeError`. Повторный прогон — 9 passed, обе проверки Ruff и `git diff --check` прошли.
- **Accepted, 2026-11-20.** Владелец подтвердил, что после исправления при ручном выходе из трея QML `TypeError` больше не появляется. Реализация эксперимента вошла в `3e79806`.

Ручная проверка в PowerShell из корня:

```powershell
.\.venv\Scripts\python.exe -m jarvis --ui-spike
$LASTEXITCODE
```

Найти значок JARVIS, при необходимости раскрыть скрытые значки трея. Через меню выбрать «Открыть» и нажать «Отправить тестовое событие». Статус мониторинга остаётся выключенным, подпись события меняется. Закрыть окно крестиком, открыть снова через трей и выбрать «Выход» при открытом или скрытом окне. Ожидаемый код завершения — `0`. Чтобы проверить оба варианта выхода, запустить эксперимент дважды.

## Task log template
- Task ID / status (Not started, In progress, Review, Accepted, Blocked):
- Scope / changed files:
- Commands run and actual results (pass/fail/skipped/not run):
- Native Windows verification and manual reproduction:
- Unmet acceptance criteria / risks / decisions:
- Owner approval / commit hash (if applicable):

Do not mark Accepted until owner confirms. No real activity data or private logs here.
