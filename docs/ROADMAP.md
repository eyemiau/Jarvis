# JARVIS — Roadmap & implementation queue v1.0

Старт: документация; код ещё не написан. Реализовывать одну согласованную задачу за раз. Статусы и результаты в PROGRESS.md. Тесты из TESTING.md обязательны в применимой части. Идентификаторы задач — предложенная декомпозиция, корректируются без изменения утверждённого объёма только с уведомлением владельца.

## M0.1 — Foundation
| ID | Задача | Проверяемый результат / предел |
|---|---|---|
| M0.1-01 | Bootstrap | Нативное Windows окружение, src layout, uv/lock, Python/Qt/sqlite versions, Ruff/pytest, минимальный entry point и тест. Никакого мониторинга/БД реальной истории. Не включать автозапуск. |
| M0.1-02 | Qt + Windows technical spike | Минимальное QML окно/tray и эксперимент с message loop в отдельном потоке. Windows-адаптер проверять на имитации системных событий. Реальные сведения об активных окнах до готовности согласия и фильтрации не собирать. Измерить ресурсы, ограничения и завершение приложения; записать результат в PROGRESS/DECISIONS. |
| M0.1-03 | Storage and state | Temporary DB, migrations, Single Writer, WAL, runtime checkpoint, fake clock, проверка транзакций, gap/restart. Не подключать реальный мониторинг. |
| M0.1-04 | Consent and privacy gate | First-run settings, opt-in, pause/resume, exclusions, видимый статус, защита очередей/логов; fake adapter tests. Сбор реальных данных заблокирован до выполнения этой задачи. |
| M0.1-05 | Interval engine | Синтетические события и опрос по ADR-16. Полуоткрытые интервалы с происхождением по ADR-17, разрывы и атомарный checkpoint по ADR-14. План ниже. |
| M0.1-06 | Native tracker wiring | Windows adapters, три основных потока, bounded queue, tray и controls, natively opt-in, shutdown. Перед подключением реального мониторинга обеспечить один экземпляр приложения на локальный профиль (ADR-13). После M0.1-04 провести нативные проверки foreground/input/lifecycle с явным согласием и фильтрацией. Идентификатор и разрешённые детали читать для одного объекта наблюдения. При смене окна, повторном использовании дескриптора или невозможности подтвердить идентичность отбросить результат. Проверить отсутствие перекрытий и записи исключений, lock/sleep, пропуск, restart. |
| M0.1-07 | Acceptance | Все M0.1 тесты, проверка человеком, smoke test Windows, ресурсный baseline, обновление документов. Остановиться перед M0.2 до согласия. |

Gate: реальная история записывается только с согласия, pause/exclusions действуют до записи, tracker работает при закрытом окне, база переживает перезапуск, gap не выдуман. Начальное восстановление истории, не финальный recovery сессий.

### План M0.1-05 — Interval Processor

План согласован владельцем. Результаты проверки реализации приведены в PROGRESS.md.

1. Дополнить контракт разрешённого наблюдения метками захвата UTC и монотонного времени, идентификатором запуска, порядковым номером и источником. Поколение Privacy Gate сохраняется от начала наблюдения до доставки. Явную потерю передавать Core без деталей приложения и независимо от свободного места в очереди.
2. В Core последовательно обрабатывать синтетические события и опросы по правилам TDD §5. В памяти держать один текущий foreground-интервал. При смене приложения, происхождения или разрыве завершать участок. Пауза, отзыв согласия и приватный режим инвалидируют отложенную работу старого поколения до подтверждения ограничения.
3. Подготовить миграцию SQLite для полуоткрытых интервалов с `run_id`, нормализованным `app_id`, UTC-границами, монотонной длительностью, источником и происхождением. Database Writer сохраняет изменения и соответствующий checkpoint одной транзакцией по ADR-14. При неопределённом исходе перечитывать зафиксированную пару. После аварии начинать с нового разрешённого наблюдения.
4. Проверить T01–T07 на FakeClock, синтетическом адаптере и временной БД, включая граничные случаи из TESTING.md. Критерий приёмки — точные границы, длительности и происхождение после повторного открытия БД, без начисления времени в неизвестных периодах. Завершить полным pytest, Ruff, проверкой diff и наличия миграции в wheel. Нативный трекер относится к M0.1-06, редактор — к M0.2.

## M0.2 — Analytics
| ID | Задача | Результат |
|---|---|---|
| M0.2-01 | Classification + thresholds | Категории, rules, user/provisional/unknown, thresholds, long uncertain separately; fake time tests. |
| M0.2-02 | Sessions | State machine и одна незавершённая сессия, явные start/pause/resume/end, связь interval. Не начислять время без сессии, не смешивать цель и elapsed. Без сложных режимов. |
| M0.2-03 | Corrections | Manual category override/confirm/revoke, отчёт пользуется effective classification, original observation unchanged. Редактор интервалов относится к M0.2 по AN-05. Массовые правки остаются за пределами задачи. |
| M0.2-04 | Report engine | Дневные totals и composition, coverage/gaps, local day boundary, no double count, read-only query. |
| M0.2-05 | QML pages | Dashboard, Analytics, Sessions; empty/unknown/loading/error, keyboard/privacy indicator. |
| M0.2-06 | Acceptance | Unit/integration/UI/native tests, проверить 45 min no input, категорию и конфликт сессии; продемонстрировать дневной отчёт. Human gate. |

## M0.3 — Control & Reliability
| ID | Задача | Результат |
|---|---|---|
| M0.3-01 | Command/action framework | Registry, source/parameter validation, deny unknown, минимальная L0/L2/L3 policy, action log; тест защиты от shell/args bypass. |
| M0.3-02 | Known app launch & command panel | Текстовые команды без LLM, registered apps, проверка результата/отказ, горячая клавиша, no focus stealing. |
| M0.3-03 | Session recovery | Clean shutdown vs restart/crash/unknown, PendingRecovery, nonblocking choice, no backfill. Без реального выключения в automated tests. |
| M0.3-04 | Backup & data controls | SQLite backup API, restore тест на временной БД, opt-in/policy, согласовать retention/deletion; минимальный безопасный контроль данных до регулярного использования. |
| M0.3-05 | Reliability & performance | DB/queue/worker failures, full acceptance, run/exit, natively measured baselines, privacy regression. Зафиксировать результаты и известные ограничения; решение о выпуске принимает владелец. |

## M1 — Full MVP (детализация после M0)
Режимы и overlay Gaming, workspaces, текстовые сценарии и L1 trust/revocation, локальный Spotify/media/system adapters, недельные отчёты, мягкие напоминания, локальный PTT затем opt-in wake word. Сроки хранения/экспорт расширяются. Перед реализацией каждого блока уточнить зависимости и тесты. Ни одной LLM-зависимости для M1.

## M2 — Optional Local AI (после M1)
Ollama adapter, typed proposals/permission lineage, explain computed analytics, тайм-ауты/отмена, gaming gating, optional explicit selected-window analysis. Отдельно определить модели, ASR/TTS (ASR/TTS нужны к голосовому M1), формат сценариев до их реализации. Браузерная аналитика — отдельное решение, не обещание M2.

## Definition of Done для каждой задачи
Согласованный scope; реализация; реальные тесты (отдельно passed/failed/skipped/not run); smoke instructions; review diff; docs/progress updated; пользователь подтверждает изменения; commit только после явного разрешения. Не переходить автоматически к следующей задаче. Если нативный тест недоступен, не считать требование полностью принятым.
