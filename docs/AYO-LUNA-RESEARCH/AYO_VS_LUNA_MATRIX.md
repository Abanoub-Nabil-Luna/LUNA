# AYO systems vs LUNA needs (PROVISIONAL)

"LUNA needs it?" is taken from the Master Execution Brief (the only LUNA requirements document received). **"Existing in LUNA?" is UNKNOWN for every row: LUNA-LABS has not been inspected, so no row may be marked Yes/Partial/No yet.** Required Action is what I'd do *if* the audit shows the capability missing or weak; items marked "build standalone" were built in this pass as unintegrated modules.

| AYO system | LUNA needs it? | Existing in LUNA? | Required action (provisional) | Status in this pass |
|---|---|---|---|---|
| Global access + Silent Ask | Yes (service side) | Unknown | Rebuild hotkey/ask-router service if missing; UI is ChatGPT's | Not built (needs Windows APIs) |
| Voice activation | Yes (opt-in) | Unknown | Improve; blocked on wake-word model license + mic consent | Policy gate built; detector not built |
| Screen understanding / region / hover | Yes | Unknown | Rebuild as layered router | **Router built (fake providers)**; real Windows providers not built |
| Computer control | Yes | Unknown | Improve with verify-after-act + approvals | **Task runner + verify + permissions built**; UIA drivers not built |
| Browser control | Yes (critical) | Unknown | Rebuild with per-browser adapters | **Interface + fake built**; real adapters need Playwright/Selenium (no network) |
| Task agents / monitoring | Yes | Unknown | Rebuild state machine + events | **Built** |
| Memory | Yes | Unknown | Rebuild/Improve | **Built (SQLite + FTS5, Arabic-aware)** |
| Lore Web | Data model only | Unknown | Provide graph data; rendering = UI track | **Graph export built** |
| Proactive assistance | Yes (opt-in) | Unknown | Rebuild with explanations | **Built** |
| Incognito / Gaming / Privacy modes | Yes | Unknown | Rebuild as one policy service | **Built** |
| Approvals / permissions | Yes (core) | Unknown | Rebuild centrally | **Built** |
| File and document intelligence | Yes | Unknown | Improve | Not built |
| Web research | Yes | Unknown | Improve | Not built |
| Your Usual / workspace | Maybe | Unknown | Defer until audit | Not built |
| Gmail inbox | No (needs approval) | Unknown | Skip | — |
| Themes, 3D Lore Web, credits | No / UI track | n/a | Skip | — |
