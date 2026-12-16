# Private Health Workspace Schema

The workspace belongs to the user and must be separate from the public VEIO repository.

## Suggested structure

```text
private-health-workspace/
├── onboarding/status.md
├── profile/health-profile.md
├── goals/active-goals.md
├── journal/
├── data/checkins.csv
├── data/metrics.csv
├── data/activities.csv
├── data/nutrition.csv
├── data/imports/
├── knowledge/index.md
├── knowledge/inbox/
├── knowledge/library/
├── plans/current-plan.md
├── reviews/
└── audit/log.md
```

This is a suggested schema, not a requirement to create every folder. Create it only after explicit user approval.

## Read and write rules

- Treat `knowledge/inbox/` and `data/imports/` as immutable raw input.
- Put interpretations in `knowledge/library/` or dated reviews.
- Keep the profile limited to durable, confirmed context.
- Keep active goals current; preserve superseded goals in dated reviews instead of silently deleting history.
- Record the current agreed plan with a start date and review date.
- Keep audit events minimal. Do not duplicate sensitive details in audit logs.
- Use ISO dates and explicit timezone offsets when timing matters.
- Preserve supplied units. Add normalized values in separate fields.
- Do not rewrite the original export.

## CSV conventions

Use UTF-8, commas, one header row, and one observation per row. Quote free text.

- `checkins.csv`: sleep, energy, stress, soreness, pain, and optional notes.
- `metrics.csv`: values such as heart rate, blood pressure, steps, weight, and wearable estimates, including unit and source.
- `activities.csv`: workouts, sport, mobility, walks, duration, distance, and perceived effort.
- `nutrition.csv`: optional meal or pattern observations. Calories and macros may remain blank.

If a device export contains richer data, preserve the original in `data/imports/` and create a normalized copy only when useful.

## Journal conventions

A journal entry should include date, status, the user's original text, a separate reflection, and up to three small action points. Do not turn emotional disclosure into a performance score.

## Durable-memory test

Before saving information to a durable profile, verify that it is explicitly provided or confirmed, likely to matter later, more durable than a one-day state, authorized for storage, and storable with minimal detail. Otherwise keep it in the dated note or do not save it.

## Version-control safety

Use private, access-controlled storage. Do not weaken ignore rules or place the user's health data in a public repository. Synchronization is optional and must be deliberately configured by the user.
