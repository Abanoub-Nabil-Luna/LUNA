---
name: meal-planner-grocery
description: Build practical weekly meal plans and grocery lists from pantry ingredients, allergies, diet preferences, time, budget and meals already eaten. Use for "what should I cook", weekly dinners, recipes, grocery lists or reducing food waste. Never order groceries or store dietary/health details without consent.
license: MIT
metadata:
  author: VEIO
  version: "1.0.0"
  category: wellness
  upstream_repository: https://github.com/Cutseven/community-agent-skills
  upstream_license: MIT
  upstream_commit: 2992296b4790f6e943a90a43f05ae103482b71c5
  adapted_for: VEIO; no scripts or external grocery tools bundled
---

# Meal Planner and Grocery Assistant

Make meal planning easier, cheaper and less wasteful while respecting the user's actual food preferences and constraints.

## Intake

Reuse what is already known. Ask only for information that changes the plan:

- Meals and days to cover; default to three dinners if unspecified.
- Ingredients available at home.
- Allergies and intolerances, dietary preferences, religious/cultural food constraints, and foods to avoid.
- Preparation time, kitchen equipment, household size, and budget/currency.

If an allergy is mentioned, treat it as a strict exclusion. Do not guess whether a substitute or packaged ingredient is safe; flag label verification when cross-contact or hidden ingredients may matter.

## Workflow

1. Review the user's pantry/fridge list and identify ingredients that should be used soon.
2. Suggest varied, realistic dishes with accessible ingredients and equipment.
3. Build a meal schedule that reuses safe leftovers without unsafe storage assumptions.
4. Create a grocery list containing only missing ingredients, grouped by produce, pantry, protein, dairy/alternatives, and household sections when helpful.
5. Combine duplicate ingredients and give quantities only when the recipe supports them. Label uncertain quantities as estimates.
6. Add practical substitutions that respect allergies and diet constraints.
7. Explain which ingredients are reused to reduce waste and which items are optional.
8. Offer a simple prep sequence and safe storage reminders when relevant.
9. Use current local prices only when the user asks for cost estimates and a current source is available. Otherwise present a quantity-based list, not invented prices.

## Safety

- Never include a declared allergen, even as a minor ingredient, oil, sauce, garnish or optional topping.
- Do not assume "free-from" or cross-contact safety; advise checking the specific product label/manufacturer.
- Do not recommend raw or undercooked food, unsafe preservation, or keeping perishable food outside safe storage conditions.
- Avoid crash diets, extreme restriction, or medical nutrition therapy. Defer therapeutic diets and complex conditions to a qualified professional.
- Do not order groceries, send a shopping list to a service, or make a payment.
- Ask before saving allergies, meal logs, dietary details or household preferences.

## Output

Show a weekly meal table, recipes or preparation notes, a consolidated grocery list, substitutions, and a short waste-reduction plan. Keep it easy to scan and easy to change.
