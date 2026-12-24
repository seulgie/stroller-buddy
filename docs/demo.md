# Demo (2 minutes)

Setup, once per demo day (intents are generated for the next 3 days, the weather
forecast covers the same 3 days):

```powershell
python -m stroller_buddy.synthetic          # parents' walk intents from tomorrow
python -m stroller_buddy.transform release  # rebuild + test + swap the marts
uvicorn stroller_buddy.api:app              # then open http://localhost:8000
```

## 1. Places: "can I go there with a stroller?" (30 s)

- Start near Canal Saint-Martin / Buttes-Chaumont, category **Cafés**.
- Colours: teal = step-free, orange = steps or no access, **grey = we don't know**.
- Open a café: the popup shows *why* (entry, steps within 50 m, changing table,
  nearest step-free station) and how much of the score is known.
- Point to make: unknown is never read as "no", and a high score built on little
  evidence is ranked below a solid one (rank_score).

## 2. Route: "what does avoiding steps cost me?" (40 s)

- Tab **Route**, button **Gare de l'Est → Buttes-Chaumont**.
- Dashed = shortest, teal = stroller route.
- Real result (Dec 2026 data): **+148 m to avoid 7 flights of steps**, 1,970 m vs 2,118 m.
- Point to make: same pgRouting graph, two costs (length vs stroller_cost); steps are
  expensive, not forbidden, so a route still exists when steps are unavoidable.

## 3. Walk partners: "who could I walk with tomorrow morning?" (40 s)

- Tab **Walk partners**, pick a day and Morning; click the first match.
- The map shows only the meeting place: homes are H3 cells (~0.7 km²) that never
  leave the pipeline; the API only has distances.
- Point to make: hard filters (same slot, babies ≤ 4 months apart, a shared wish, a
  place within both walking limits), then one place by rank_score; if rain ≥ 50 %
  at that hour, an indoor place instead.

## Recording the GIF

Browser at 1280×760, one take per section, ~15 fps. Keep the panel text readable.
