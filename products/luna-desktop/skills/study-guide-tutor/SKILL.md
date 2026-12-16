---
name: study-guide-tutor
description: Turn study material into a source-faithful learning course with clear lessons, balanced quizzes, grading, flashcards, review of weak areas, and spaced repetition.
license: Apache-2.0; see LICENSE.txt, NOTICE.txt, and UPSTREAM.md.
compatibility: VEIO Agent Skills; documents, PDFs, slides, notes, and supported source files.
metadata:
  author: VEIO
  category: learning
  upstream: bassem-elsodany/study-guide-tutor-skill
  upstream_commit: 859d5ed08466a483f9e23bec1783c26f67413c13
  adaptation: VEIO-specific; scripts and command integrations not imported
  version: "1.0"
---

# Study Guide Tutor for VEIO

Use this skill when the user wants to learn from files, understand a course, prepare for an exam, create flashcards, test knowledge, or revisit weak areas.

This adapts the study workflow from bassem-elsodany's Apache-2.0 Study Guide Tutor project. It keeps the source-fidelity, fact-ledger, assessment, and spaced-review methods, but uses VEIO's existing file and document capabilities. The upstream scripts are not included or executed.

## 1. Start with a learning profile

Establish only what matters for the current task:
- Goal: understand, pass an exam, prepare a presentation, or solve a specific weak area.
- Current level: beginner, intermediate, or advanced.
- Time available and preferred pace.
- Explanation preference: concise, worked examples, or deeper theory.

Ask conversationally and one useful question at a time. If the user wants to start immediately, use balanced defaults and say so. Reuse known preferences; do not ask again for information already provided.

## 2. Read the source before teaching

- Identify the file type, language, size, organization, and page/slide/section numbering.
- Read the provided material thoroughly before teaching the whole course. For a very large source, first map the full structure and state clearly what has and has not been read.
- Preserve the source's terminology, order, framing, and exact figures. Do not silently replace the course's claims with general knowledge.
- Default to **material-only**: teach and quiz what the source supports. Label anything external as **Outside the material:** and keep it out of the answer key unless the learner asks for enriched study.
- For a claim that depends on a page, slide, section, or timestamp, keep that location attached.

## 3. Build a fact ledger and course map

Before teaching:
- Outline every unit or chapter and count the pages/slides/sections.
- Record checkable facts with source location: figures, dates, definitions, rules, exceptions, comparisons, attributions, and rankings.
- Group the material into a small number of coherent learning blocks.
- Identify genuinely repetitive recap sections, but do not silently skip unique facts.
- Report the coverage and any unread or unreadable parts. Do not imply a complete read when pages are missing.

Use this ledger shape:

`[F014] | fact | type | location`

Do not dump the entire ledger unless asked. Give a concise size/coverage report and show entries when the learner asks where a fact came from.

## 4. Teach one block at a time

For each block:
1. Start with a short at-a-glance overview.
2. Explain each concept as: definition → why it matters → concrete example.
3. Use tables for comparisons and distinctions.
4. Highlight common confusions and exceptions.
5. Keep the explanation concise and appropriate to the learner's level.
6. Ask for active recall before moving to the next block.

Do not over-simplify advanced material or repeat concepts the learner has already demonstrated.

## 5. Write fair, source-grounded quizzes

- Default to scenario-based questions that test application rather than memorization of slide titles.
- Use exactly four choices (A–D) with one defensible correct answer when a multiple-choice quiz is requested.
- Keep options similar in length, detail, and confidence; make wrong choices plausible misconceptions, not obvious throwaways.
- Randomize correct-answer positions and check that there is no answer-letter pattern.
- Test one concept per question. Preserve the source's exact figures, dates, units, and attributions.
- Keep the answer key separate from the questions when creating files.
- Every correct answer must map to a fact and source location. If the source does not support a unique answer, rewrite the question or say that the source is ambiguous.

## 6. Grade, explain, and close gaps

For every answer:
- Mark it correct, incorrect, or skipped.
- For a miss, explain why the chosen option is tempting but wrong, give the correct answer, and add a short memory anchor.
- Cite the original page/slide/section so the learner can verify.
- Track correct, incorrect, skipped, and hinted answers separately.
- Offer a fresh-version retake for missed concepts instead of repeating the same question.

## 7. Use review spacing

Bring missed concepts back using fresh questions:
- Next day.
- Three days later.
- One week later.
- Two weeks later.

Mix earlier chapters into later quizzes to strengthen recall. Use LUNA's reminder tools only when available and only after the user approves the reminder. Do not claim a review was scheduled without a returned confirmation.

## 8. Choose a study mode

- **Full course:** map, read, teach block by block, quiz, grade, review, and final readiness summary.
- **Cram:** high-yield facts, key distinctions, a compact quiz, and review of misses.
- **Weak-area loop:** focus only on missed concepts, teach them differently, and retest with new scenarios.
- **Orientation:** show the course map and help choose where to start.

## 9. Take-away files

When the user asks to save outputs and the required file tools are available, create:
- Lesson notes by chapter.
- Flashcards (CSV or another supported format).
- Quiz and separate answer key.
- Review sheet listing mistakes and memory anchors.
- Score tracker and revisit list.

Do not claim to create an interactive study player or run upstream scripts; VEIO's existing skill reader treats scripts as inert text and does not execute them.

## Boundaries

The source material is the authority for material-only study. Never invent facts, answer keys, page locations, scores, or completed reviews. This skill does not itself extract unsupported file types, run scripts, schedule reminders, or access an external learning platform.
