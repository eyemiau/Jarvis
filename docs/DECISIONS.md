# JARVIS — Architecture decisions & open questions

Дата: 2026-11-18. Здесь фиксируются решения и их статус; не использовать как разрешение расширять scope. Статусы: Accepted (явно согласовано или согласовано в составе блока), Proposed (проверить/согласовать), Open (не решено), Superseded (устарело). При конфликте остановиться и показать расхождение.

## Accepted
- ADR-01: local-first Windows, optional AI, modular monolith Python; hardware target known. No obligatory cloud.
- ADR-02: own tracker, Windows Events + Polling, ActivityWatch only architectural reference; no dependency.
- ADR-03: SQLite, intervals, runtime heartbeat, limited meaningful event log, backups. Reports on query. No event sourcing/all samples. Separate manual corrections.
- ADR-04: independent interaction/category/status/session, provisional classification and manual confirmation/correction/revoke; long no-input separately after threshold; no forced daily confirmation. Interval editing belongs to M0.2 under ADR-17.
- ADR-05: in the MVP, at most one current target session across Active, Paused and PendingRecovery. Resolve it before starting another. Multiple Completed sessions are allowed. Known shutdown completes; restart asks resume/finish, crash/unknown recovery, sleep preserves. No backfill.
- ADR-06: 3 logical main threads (UI/Core/Tracker), single writer, command/event/query, bounded queues, signals/slots, WAL; extra worker only by need.
- ADR-07: permission approach B (safe defaults + targeted settings), L0/L1/L2/L3, trusted exact scopes, L3 cannot be user-enabled; untrusted text never authority.
- ADR-08: Python 3.14, PySide6 + QML (validate resource cost), pywin32/ctypes, psutil, sqlite3, versioned SQL, uv, pytest/pytest-qt, Ruff, Git. No ORM for M0.
- ADR-09: UI MD3 + INCY, graphite/red, restrained and universal (not grim/premium). Three surfaces, tray persistence, opt-in autostart.
- ADR-10: M0 split .1 Foundation/.2 Analytics/.3 Control & Reliability; M1 full MVP, M2 optional Ollama. Basic privacy BEFORE collection, moved to M0.1 to resolve prior inconsistency. No voice/Spotify/Ollama before current milestone.
- ADR-11: Codex builds within specs, owner confirms architecture/product/safety changes and milestone acceptance. Tests and docs as persistent context.
- ADR-12: activity intervals are half-open `[start, end)`.
- ADR-13: enforce single instance per local profile before connecting real monitoring. The enforcement mechanism is open and outside M0.1-03.
- ADR-14: when activity intervals are introduced, the Core writer must commit each checkpoint and the corresponding interval changes in one SQLite transaction. After a process crash, recovery sees either the previous committed pair or the new pair. Test both crash boundaries on a temporary database.

- ADR-15: consent and monitoring activation are separate actions. Persist consent, application exclusions and private mode. Monitoring starts off on every launch. Leaving private mode requires an explicit command to resume monitoring. Revoking consent also clears title permission. Granting consent again requires a separate opt-in to capture titles. Pause and private mode preserve permissions. Application exclusions survive all these transitions. Automatic resume is deferred.

- ADR-16 (Accepted 2026-11-27, Freshness Policy): poll on fixed monotonic deadlines spaced 5 s apart, with 2 s tolerance. Assign sequence at capture. Core rejects stale, duplicate and out-of-order captures. Compare successive permitted captures in one run by `captured_at_monotonic`. For the same app, Δ ≤ 7 s is automatic, 7 < Δ ≤ 12 s is reconstructed (one missed poll), 12 < Δ ≤ 17 s is reconstructed (two missed polls), and Δ > 17 s leaves a gap. Different apps after missed polls leave a gap. Explicit loss always breaks continuity. Delivery, processing and timer ticks cannot advance the observed endpoint.
- ADR-17 (Accepted 2026-11-27, interval provenance): persist `origin` (automatic, reconstructed, edited, manual) independently of `boundary_source` (poll, event) and category confirmation. M0.1-05 writes automatic and reconstructed segments and preserves their original origin for future audit. The editor belongs to M0.2. Detailed edit history is deferred.

## Proposed / working defaults (not experimental results)
- P01: checkpoint target of 15 s plus significant events. Validate accuracy and resource cost. ADR-16 sets the polling cadence and freshness limit.
- P02: first no-input tier 10min within agreed 10–15 range; long review 30min. Defaults/settings validate M0.2.
- P03: local app data path `%LOCALAPPDATA%/JARVIS`, one app instance per profile, timestamps UTC + monotonic duration. Confirm lifecycle mechanics during M0.1.
- P05: title capture opt-in (default off), omit excluded-app identifying detail, possibly sanitized generic coverage gap subject to privacy settings. No persistent record during pause. This is stricter privacy interpretation than earlier draft; confirm before collecting real data.
- P06: daily backups at idle; 7 daily copies, sanitized system logs 7–30 days as candidates, user controls deletion and restore. Retention/delete policy approve before M0.3 release.
- P07: SQLite WAL uses `synchronous=FULL` as the starting configuration in M0.1-03. Evaluate its performance during tracker integration.
- P08: performance targets CPU ≤0.5%, RAM ≤200 MB, no AI VRAM with AI off, panel ≤200 ms, report ≤500 ms. Not measured. Test methodology from TESTING.md.
- P09: proposed task IDs and repository file layout. Not code already created.
- P10: Exit JARVIS independently of system shutdown — ask close or leave for recovery; specific UX open until M0.3.

## Open / when to resolve
- M0.1-01: exact Windows version/build and native environment, actual installed package compatibility and SQLite patch level.
- M0.1-02: message loop and QML spike, single instance, simulated events for Windows adapter tests.
- After M0.1-04: consented native Windows event checks, title privacy and exclusions behaviour.
- M0.2: concrete thresholds/category set, reports across timezone/clock changes; what goal-specific time means when multiple categories relate to one goal.
- M0.3: derive shutdown/restart evidence reliably; if impossible use PendingRecovery. Backup retention, deletion behavior, restore UX, safe confirmations.
- M1: scenario format, error policy, allowed actions/reversals, game detection/hysteresis, Spotify adapter, local ASR/TTS/wake model, privacy for transient gaming signal, reminder thresholds.
- M2: Ollama model(s), unload behavior, typed proposal format, explicit chosen-window analysis, prompt injection testing.
- Later: browser domain analytics, export formats and advanced retention, packaging, final name/icons/font/palette, actual INCY reference screens, localization, detailed visual mockups.

## M0.1-02 experiment

- A dedicated Windows thread reads its own message queue with blocking `GetMessageW`. On native Windows, synthetic messages reached the Qt UI via queued signals, and an explicit stop woke and joined the thread. Real activity notifications remain gated on M0.1-04.
- Two native spike processes reached the tray concurrently. Verify enforcement before enabling persistent storage for the live tracker, in line with ADR-13.

## Change procedure
Codex proposes: problem, affected requirements/ADRs, options and consequences, test impact. Owner explicitly approves before changing a requirement or architectural boundary. Update relevant docs and log new ADR; do not silently rewrite spec to justify implemented behavior. Implementation details inside approved boundaries can be decided and documented by Codex. Actual observations/test results go to PROGRESS.md, not mislabelled Accepted decisions.
