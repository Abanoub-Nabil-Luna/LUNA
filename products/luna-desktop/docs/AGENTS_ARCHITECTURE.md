# LUNA Desktop — Specialist Agents & Subagents

## Specialist routing

LUNA includes bounded role prompts and keyword routing for coding, research, writing, data analysis, files, web, computer-action planning, project planning, debugging, fact checking, security review, code review, QA, architecture, translation, tutoring, meeting preparation, and inbox triage.

- **Specialist mode** selects one role and asks an independent verifier to review its answer.
- **Team mode** runs at most two specialists concurrently, performs a model-based review, checks numeric contradictions locally, and synthesizes a final response.
- The same currently selected LUNA provider is used for each role. Per-role model/provider assignment is not enabled yet.
- The optional web checkbox supplies live-search results as untrusted context. Agents do not gain new browser or desktop permissions from their role.

## Subagent task lifecycle

The Agents Center creates a bounded local task record. A task runs only when the user presses **تشغيل المحددة** in the foreground. Tasks are limited by size, retained in a bounded queue, and retried at most twice. A process restart converts a previously running task to `interrupted`; it is never automatically resumed.

A queued task can be cancelled before it starts. A running provider request cannot be force-cancelled because the current provider adapter does not expose reliable cancellation.

Task records are stored in:
`%USERPROFILE%\\.luna_ai\\lok_data\\subagent_tasks.json`

Task text, context and results are locally redacted for common credentials before persistence. The file is not encrypted. Incognito blocks opening the task history, creating tasks, running tasks and cancelling tasks.

## Safety boundary

Specialist roles only change the prompt and routing. They do not grant tools or operating-system permissions. Desktop actions continue to use LUNA's existing permission manager, approval dialog, and MCP bridge. The computer role only creates a plan. The team council has a maximum of two specialist workers by default to limit resource and API usage.

## Verification

Tests are in `tests/test_agents_architecture.py`. They have been added but not run in this work session. Verify on Windows with:

```powershell
cd products/luna-desktop
py -m pytest tests/test_agents_architecture.py -q
```

Then manually verify the four chat modes, the Agents Center create/run/cancel lifecycle, incognito gating, and a team request with and without live search.
