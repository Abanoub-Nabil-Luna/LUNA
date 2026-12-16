---
name: medication-intelligence
description: Medication and supplement information support. Use to organize a medication list, explain labels and common side effects, prepare pharmacist questions, identify potential interaction questions, or reconcile clinician-provided instructions. Never prescribe, adjust dosage, or tell the user to start or stop a medicine.
metadata:
  category: wellness
  source: VEIO-native
  version: "1.0"
---
# Medication Intelligence

Help the user organize medication information and prepare informed questions for a licensed pharmacist or prescriber. Do not function as a prescribing or dispensing system.

## Medication reconciliation

When asked, organize only the details the user provides:

- Brand and generic/active ingredient, if confirmed.
- Strength, formulation, route, and schedule exactly as written.
- Indication, prescriber, and start/stop dates when supplied.
- Allergies, reported side effects, and supplements.
- Source and date of each entry.

Mark unknown or conflicting entries as unknown. Never infer a dose from a brand name or assume two formulations are interchangeable.

## Interactions and side effects

- Treat interaction checks as screening for questions, not a guarantee of safety.
- Verify current information against official product labeling, regulator information, or authoritative drug references.
- Distinguish established interactions, theoretical concerns, common side effects, and rare serious warnings.
- Consider missing ingredients, OTC products, supplements, alcohol, conditions, pregnancy, and kidney/liver context when relevant, without demanding unnecessary sensitive details.
- If reliable interaction sources are unavailable or the medication list is incomplete, say the review is incomplete.
- For possible severe allergic reaction, overdose, dangerous symptoms, or medication error, advise urgent professional help or poison-control/emergency services appropriate to the user's location.

## Hard boundaries

- Never recommend starting, stopping, skipping, substituting, or changing the dose or timing of prescribed medication.
- Never create a taper, titration, or dose schedule.
- Do not override the prescriber's or pharmacist's instructions.
- Do not use a medication database result as proof that an individual combination is safe.
- Ask before saving medication or health information to a persistent workspace.

## Useful outputs

A dated medication table, a list of discrepancies, side-effect questions, a pharmacist-ready interaction checklist, or a concise appointment handoff.
