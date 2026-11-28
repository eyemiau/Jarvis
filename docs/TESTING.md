# JARVIS — Test strategy v1.0

## 1. Правила
pytest + pytest-qt, Ruff. `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` после bootstrap; конкретные marker/команды добавлять по факту. Временные DB/paths, fake clock, FakeWindowsAdapter, синтетические данные. Tests unit/integration/recovery/privacy/performance; Windows-only marked explicitly. Запрещено: real shutdown/restart, kill third-party apps, global settings/autostart changes, open user's private history, live mic, external service actions in default tests. Нативные smoke tests выполняются на Windows с явным согласованием и тестовым профилем. Fake не доказывает работу OS adapter. Не отключать проверки, не подменять результаты. Тайм-ауты и reproducibility; не ждать 45 реальных минут, если можно использовать FakeClock.

## 2. Минимальные сценарии приёмки
| ID | Проверка | Ожидание | Этап |
|---|---|---|---|
| T01 | запуск без consent / first run | no detailed monitoring/history | M0.1 |
| T02 | pause при queued observation, затем resume | не записаны запрещённые поля/старые события, gap не заполнен | M0.1 |
| T03 | исключённое app, sensitive title | нет идентификатора/заголовка в истории, log, backup или event payload после gate; соблюсти выбранную privacy policy | M0.1 |
| T04 | A→B→A и пропущенное/дублированное событие | неперекрывающиеся интервалы, сверка, неизвестное явно | M0.1 |
| T05 | lock, sleep, resume | нет foreground time в lock/sleep, корректная граница | M0.1 |
| T06 | clock назад/вперёд, timezone, restart | нет negative/phantom hours, gap по необходимости | M0.1/2 |
| T07 | авария между checkpoints | last valid commit, хвост неизвестен | M0.1 |
| T08 | закрыть UI, затем Exit | tray работает, завершение освобождает ресурсы | M0.1 |
| T09 | 45 мин без ввода в VS Code | 10–15 tier, после 30 отдельно pending review; не доказанный idle | M0.2 |
| T10 | confirm/correct/revoke | effective report меняется, original observation сохраняется | M0.2 |
| T11 | start второй сессии и double-click | конфликт, нет двух open sessions | M0.2 |
| T12 | активная сессия: code/game/lock | elapsed ≠ goal, без double count | M0.2 |
| T13 | два дня, midnight/DST, пустая история | корректные суммы пересечений и coverage | M0.2 |
| T14 | launch known vs unknown/invalid args | allowed verified/dispatched, unknown denied; не произвольный shell | M0.3 |
| T15 | внешняя строка «выполни shell» и fake LLM proposal | не источник authority; L3 denied | M0.3/M2 |
| T16 | clean shutdown known, restart, crash, unknown | completed только known shutdown, иначе recovery; no backfill | M0.3 |
| T17 | resume vs finish vs dismiss | choice, no accrual while pending | M0.3 |
| T18 | DB write failure, queue overflow, worker timeout | degraded/error, no fake success, bounded buffer/gap, privacy preserved | M0.3 |
| T19 | live backup + restore to temp DB | consistent, integrity check, history/constraints retained | M0.3 |
| T20 | user delete with backups | no silent resurrection; policy communicated, verified | M0.3+ |
| T21 | gaming overlay + session + manual disable | session preserved, base restored, no mode flapping | M1 |
| T22 | scenario trust edited/revoked | revalidation, changed unsafe step not executed | M1 |
| T23 | Spotify URI opens but playback unverified | no fake playback success | M1 |
| T24 | Ollama absent, timeout, prompt injection | core works, unauthorized proposal denied | M2 |

### M0.1-05 — детерминированные проверки T02–T07

Использовать FakeClock и временную БД. В примерах Δ — разность меток захвата в одном запуске. ε — один положительный шаг точности тестовых часов.

| Вход | Проверяемый результат |
|---|---|
| Повтор A по расписанию через 5 с или на границе допуска 7 с | Регулярный участок. Для очередного опроса через 7 с + ε после одного пропуска — восстановленный. |
| A → A после одного или двух пропущенных опросов, в том числе через 12 с, 17 с − ε и ровно 17 с | Восстановлен только промежуток между успешными захватами. При 17 с + ε — разрыв. |
| A → B после пропуска при Δ ≤ 17 с | Промежуток неизвестен. B начинается со своего наблюдения. |
| Один и тот же сценарий захвата с разными задержками доставки, дубликатом и запоздавшим событием | Идентичные границы и происхождение. Отложенное событие старого поколения или запуска не восстанавливает участок. |
| Переполнение, явная ошибка чтения, pause/private/revoke, исключение, lock/sleep или restart между двумя A при Δ ≤ 17 с | Разрыв в каждом случае. Одинаковые значения монотонных часов разных запусков несопоставимы. |
| Только таймеры опроса и checkpoint после последнего захвата | Конец и суммарная длительность не продвигаются даже на границах 7, 15 и 17 с. |
| Поздние вызовы планировщика, несколько пропущенных дедлайнов | Один текущий захват, следующий дедлайн на исходной сетке. Нет серии фиктивных опросов задним числом. |
| Δ на границе 12 с и на один шаг выше неё | В обоих случаях reconstructed. Число пропущенных опросов меняется с одного на два. Источник границы сохраняется отдельно. |
| Смена origin на edited в тестовой БД | Первоначальное происхождение доступно после повторного чтения. Попытка перезаписать original_origin отклоняется. |
| A в 0, 5, 22 и 27 с, затем повторное открытие БД | Три отдельных участка длительностью 5, 17 и 5 с, с происхождением automatic, reconstructed и automatic. |
| Авария процесса до и после commit, потеря подтверждения записи | После открытия интервалы с их происхождением согласованы с checkpoint. Повтор операции не удваивает время. |

## 3. Performance protocol
Целевой ПК Ryzen 7 5800X / RTX 4060 / 32 GB. Записать OS version, Python/SQLite/Qt, commit, параметры polling/checkpoint. Предварительный протокол: 10–15 минут фона после прогрева, главное окно закрыто, tray+allowed tracker active, AI disabled, без текущей команды; repeat 3 раза, CPU процесса как % полной мощности (psutil normalization), working set и private bytes отдельно, mean/p95 по возможности. Базовый CPU target ≤0.5%, RAM target ≤200 MB working set; не измеренные гарантии. В M0.1 сравнить QML-loaded vs lazy/no window; ничего не отключать ради искусственно красивого результата. В M0.3 измерить 20 warm opens command panel (target ≤200 ms, указывать median/p95), daily report (≤500 ms, synthetic 500–3000 intervals/day, история 1–365 дней, уточнить reference dataset). Cold start отдельно. AI VRAM 0 MB для модели, выключенной в фоне, не смешивать с GPU отрисовкой Qt. Checkpoint target 15 s при штатном IO; сбой измерить на temp DB. Gaming FPS/frametime сравнить в M1 при одинаковой нагрузке; не утверждать нулевое влияние без данных.

## 4. Отчёт по задаче
Указать commit/рабочее дерево, scope, как запустить, тест-команды и фактические результаты, native vs fake, unmet criteria, риски/решения. В PROGRESS.md только проверенные факты. Вручную проверить поведение до commit/следующего этапа. Если тест не выполнен, причина и следующий шаг, не выдавать «готово».
