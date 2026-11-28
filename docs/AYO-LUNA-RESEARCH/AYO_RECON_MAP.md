# Recon map: AYO Desktop AI Assistant (Windows)

Scope: the assistant's *behavior and internal systems*, not its look.
For: LUNA (Windows desktop assistant, repo LUNA-LABS, `products/luna-desktop/` — **not yet inspected**).
Date: 2026-11-27 · Evidence level: public text only (see docs/AYO-LUNA-RESEARCH/01 and 02). No video, screenshot, or app run.

## Sources
| # | source | URL | notes |
| --- | --- | --- | --- |
| 1 | home page + "Read me.txt" FAQ | https://heyayo.com/ | features, shortcuts, modes, privacy summary |
| 2 | privacy policy (2026-06-14) | https://heyayo.com/legal/privacy | data flows, processors |
| — | not read | ToS, /answers, release notes, videos | blockers B2 |

## Core loop
Wake it by voice or hotkey, ask about whatever is on screen (or ask it to do a PC task), and get an answer or a finished task without leaving the current app.

## Screens (reference only — LUNA's UI is the ChatGPT track)
| ID | surface | how reached | purpose | key components | states seen (as described) |
| --- | --- | --- | --- | --- | --- |
| S01 | Floating assistant / corner HUD | wake word, Ctrl+N | answer + status | status text, edge glow | standby, detected, listening, thinking, speaking |
| S02 | Silent Ask box | Alt+Shift+S | typed ask | input, mode tabs General/Screen/Agent/Crop, file drop | closed, open, answer card |
| S03 | Crop overlay | Silent Ask → Crop | pick region | drag box, quick actions | selecting, selected |
| S04 | Task card / dock | Agent mode | task state | Working / Needs you / Done, Allow/Deny | per task |
| S05 | Settings | tray/app | modes, voice, proactive interval, Gmail | toggles, timer 30/60/120 s | — |
| S06 | Memories + Lore Web | app | inspect/edit memory | rings Active Now / Core / Recent / Archive | empty, populated |
| S07 | Workspace | app | notes, tasks, reminders, Your Usual | lists | — |

## Flows
F01–F15 are in `docs/AYO-LUNA-RESEARCH/02_AYO_USER_FLOWS.md` (voice ask, silent ask, crop, hover, agent task with approval, proactive card, remember, manage memory, incognito, check-in, gaming, routines, files, inbox, first run).

## Components (behavioral, not visual)
Wake-word detector · hotkey listener · mode router (General/Screen/Agent/Crop) · screen/context reader · task runner with approval gate · memory store with 4 tiers · proactive scheduler · privacy-mode switch · STT/TTS/LLM providers (cloud in AYO).

## Inferred data model (confidence: guess — no app run)
```
Memory   id, text, tier(active|core|recent|archive), created, source        evidence: A1 Lore Web; confidence: medium
Task     id, goal, state(working|needs_you|done), steps, approvals          evidence: A1 task card; confidence: medium
Suggestion id, text, accepted|dismissed                                      evidence: A1 proactive; confidence: medium
Routine  id, name, steps(apps,links,music,focus,window layout)               evidence: A1 Your Usual; confidence: guess
Settings modes(incognito,gaming,privacy), proactive interval, persona        evidence: A1; confidence: medium
```

## Feature matrix
See `features.csv`: 42 rows.

## Out of scope
AYO's cloud, credits/billing, themes, 3D Lore Web rendering (UI), Gmail connector (needs explicit approval), phone features, any proprietary code/assets/private APIs.

## Size
Surfaces 7, flows 15, entities 5. Hard parts: approval + verification loop for computer control, Arabic voice, multi-browser control, privacy gating across all services. Size: XL for full parity; the modules built in this pass are the safety/memory/orchestration core.
