# Architecture: LUNA core modules (rebuild of AYO behaviors) — PROVISIONAL

**LUNA's real stack is NOT VERIFIED** (repo not inspected). The Replica skill's default web stack (Next.js/Supabase/Stripe) does not apply to a local Windows desktop app and was not used. These modules are therefore written as **pure Python 3.9+, standard library only, no UI, no network**, so they can be ported or wrapped once the audit shows LUNA's runtime. Nothing here is integrated into `products/luna-desktop/`.

## Stack
| layer | choice | why |
| --- | --- | --- |
| language | Python 3.9+ (assumption) | brief mentions Python/runtime compatibility; all candidates are Python-friendly |
| storage | SQLite (stdlib `sqlite3`) + FTS5 trigram | zero dependency; fast on 8 GB; trigram substring search works for Arabic |
| concurrency | threads + `threading.Event` | no event-loop assumption |
| UI link | in-process `EventBus` + JSON-serializable payloads | the ChatGPT UI track subscribes; no visual code |
| tests | `unittest` | no installs |

## Modules (all under `luna_ayo_modules/`)
| module | responsibility | key API |
| --- | --- | --- |
| `events` | pub/sub, history ring | `EventBus.publish/subscribe` |
| `policy` | one `ContextPolicy` for incognito / gaming / privacy / mic consent | `allow(capability)` |
| `permissions` | risk classification, approval requests, audit log, undo registry; secrets never allowed | `PermissionBroker.request/undo` |
| `tasks` | task state machine, verified steps, retries, cancel/pause, rollback | `TaskRunner.run/start/cancel` |
| `memory` | SQLite memory, tiers, Arabic normalization, search, graph, export/backup; separate short-term context | `MemoryStore`, `ShortTermContext` |
| `proactive` | opt-in scheduler with cooldown, rate limit, explanations | `ProactiveEngine.tick` |
| `perception` | cheapest-layer-first router with privacy gating and trace | `PerceptionRouter.perceive` |
| `browser` | adapter contract + registry + sensitive-field/CAPTCHA refusals + fake adapter | `BrowserAdapter`, `BrowserRegistry` |

## Data and event contract (for the UI track)
Events (payload is a JSON-safe dict): `policy.changed`, `permission.requested`, `permission.resolved`, `task.state`, `task.progress`, `task.step`, `memory.added|updated|deleted|blocked`, `proactive.suggestion`, `proactive.resolved`, `perception.indicator`, `perception.result`, `browser.event`. Task states: `queued running needs_permission paused done failed cancelled`.

SQLite schema (memory): `memories(id, kind, text, norm, tier, source, project, occurs_at, created_at, updated_at)`, FTS5 table `memories_fts(norm)` (trigram) kept in sync by triggers, `links(src, dst, rel)`.

## The parts that bite
- **Verification:** a step without a `verify` callable cannot be created; "done" means every step verified.
- **Fail closed:** unknown action types require approval; password entry is never approvable.
- **Cancellation:** checked between steps and exposed to steps as `ctx.cancelled`; a blocking step can't be interrupted mid-call (limitation).
- **Arabic search:** normalization (diacritics, alef/ya/ta-marbuta, Arabic-Indic digits) at index and query time; queries under 3 characters fall back to `LIKE` because trigram needs 3.
- **Not implemented:** parallel step execution, real UIA/CDP/BiDi drivers, wake word, STT/TTS, OCR, document parsing.

## Build order (this pass → next)
1. Done: events, policy, permissions, tasks, memory, proactive, perception router, browser contract.
2. After the repo audit: wire these to LUNA's existing services (no duplicates), then real adapters (UIA, Chromium/Playwright, Firefox/BiDi), then voice/OCR per 05A/05B.
