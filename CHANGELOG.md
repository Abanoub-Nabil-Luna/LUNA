# Changelog

All notable changes to LUNA LABS are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `luna_ayo_modules/` standalone core package (PR #26): events bus, context policy,
  permission broker, verified task runner, SQLite/FTS5 Arabic-aware memory, opt-in
  proactive engine, layered perception router, and browser adapter contract — with
  48 standard-library tests and AYO research docs under `docs/AYO-LUNA-RESEARCH/`.
- `main.py` unified launcher for Control Tower GUI, Control Tower CLI, and LUNA Desktop.

### Pending (reviewed, awaiting merge)
- PR #22: reviewed runtime defect fixes (SQLite session/migrations, audit
  transactions, handoff overwrite prevention, usage validation, CLI stdin input,
  unified tool permissions, dependency pinning).
- PR #16: Phase 4 runtime engines (resource manager, offline-first voice engine,
  approval-gated MCP agent bridge, MCP server registry UI, browser engine).
- PR #17–#21: Phase 5 (Git & Quality Center, dependency audit, release/update
  check, safe backup restore, quality reporting).
- PR #23: MCP settings integration and screen capture routed through adapters.
- PR #24: Handoff readiness normalization (schema v3) and local backup reminders.
- PR #25: opt-in SQLCipher encrypted-database provider with Windows Credential
  Manager key storage and verified migration/backup.
- Merge order is mandatory for #22 → #23 → #24 → #25 (stacked branches).

## [0.1.0] - 2026-11-27

### Added
- LUNA Control Tower Core 0.1: project/task management, AI provider registry,
  manual AI handoffs, reviews and approvals, usage tracking, audit history.
  Pure standard-library service layer over SQLite with a PySide6 GUI
  (`control_tower_app.py`) and a CLI (`control_tower_cli.py`).
- LUNA Desktop "Frost" (PySide6): chat with OpenAI/Gemini/custom providers,
  memory database, screen capture and OCR, document reading, web search,
  Selenium browsing, voice input/output, MCP client, Windows integration
  helpers (`luna_app.py`, `luna_integrations/`).
- CI baseline (`.github/workflows/luna-baseline.yml`): compile checks,
  Control Tower tests, desktop tests, optional-dependency smoke, and secret scan.
- Company and governance docs under `docs/` (charter, operating policy, team
  roles, definition of done, roadmap).
