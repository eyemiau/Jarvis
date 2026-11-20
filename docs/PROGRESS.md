# JARVIS — Development progress

Последнее обновление: 2026-11-20. Bootstrap проверен на нативной Windows и принят владельцем после ручного запуска.

- Current milestone: M0.1 (Foundation).
- Last completed task: M0.1-01 — Bootstrap (Accepted).
- Next: M0.1-02 — план на согласовании, реализация не начата.
- Environment: Windows x64 10.0.26200.0, CPython 3.14.10, uv 0.13.9, Git 2.55.0.windows.5, PySide6 Essentials и Qt 6.12.0, SQLite 3.53.1, pytest 9.2.0, Ruff 0.17.6.

## M0.1-01 — Bootstrap

- Созданы `pyproject.toml`, `.python-version`, `uv.lock`, `src/jarvis/__init__.py`, `src/jarvis/__main__.py` и `tests/test_bootstrap.py`. Отдельно внесены согласованные уточнения в `START_HERE.md`, `ROADMAP.md`, `DECISIONS.md` и `UI_SPEC.md`.
- Переносимые uv и Python размещены в `.local-data/bootstrap` без системной установки. Сетевой доступ для загрузки инструментов и пакетов потребовал разрешения. Первый переход с полного PySide6 на PySide6 Essentials в существующей среде привёл к ошибке загрузки QtCore. Переустановка Essentials исправила её, затем чистая среда из итогового lock-файла прошла все проверки. Ruff исключает `.local-data` с кэшем и переносимыми инструментами.
- **Passed.** `uv sync --locked --offline` установил 10 пакетов в новую среду из локального кэша. `uv run --locked --offline python -m jarvis` вывел `JARVIS bootstrap ready.` и завершился с кодом 0.
- **Passed.** Нативные импорты `QtCore`, `QtQml`, `QtQuick`, `QtWidgets` и запрос SQLite к базе в памяти. [SQLite 3.53.1 включает исправление WAL-reset](https://sqlite.org/releaselog/3_53_1.html).
- **Passed.** `uv run --locked --offline pytest` — 1 passed. `uv run --locked --offline ruff check .` и `uv run --locked --offline ruff format --check .` — код завершения 0.
- **Accepted, 2026-11-20.** Владелец подтвердил успешный ручной запуск и соответствие результата ожиданиям.
- **Not run.** QML-окно, трей, адаптер Windows, дисковый WAL и проверки реальной истории относятся к следующим задачам. В Bootstrap нет мониторинга, интерфейса, сессий, БД истории или автозапуска.

Ручной запуск в PowerShell из корня на этом ПК:

```powershell
.\.venv\Scripts\python.exe -m jarvis
$LASTEXITCODE
```

Ожидаются строка `JARVIS bootstrap ready.` и код `0`. При наличии uv в PATH среду можно подготовить командами `uv sync --locked` и `uv run --locked python -m jarvis`.

## Task log template
- Task ID / status (Not started, In progress, Review, Accepted, Blocked):
- Scope / changed files:
- Commands run and actual results (pass/fail/skipped/not run):
- Native Windows verification and manual reproduction:
- Unmet acceptance criteria / risks / decisions:
- Owner approval / commit hash (if applicable):

Do not mark Accepted until owner confirms. No real activity data or private logs here.
