# LUNA Desktop Skills

Built-in Agent Skills are stored in `skills/<name>/SKILL.md`. User skills may be installed under `%USERPROFILE%\\.luna_ai\\skills\\<name>\\SKILL.md`.

The loader discovers metadata first and loads instructions only for the selected skill. Skill content is untrusted guidance, does not grant tools or permissions, and never executes scripts. Only bounded UTF-8 text references under `references/` or `assets/` may be read. The heuristic security scan is advisory, not proof of safety.

Select a skill in Settings > Skills to add its guidance to the assistant context.
