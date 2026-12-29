---
description: List kept lead-finder runs and saved search configs
---

Run these two and show the user both lists, newest first:

- `python3 "${CLAUDE_PLUGIN_ROOT}/skills/lead-finder/scripts/leadbook.py" runs`
- `python3 "${CLAUDE_PLUGIN_ROOT}/skills/lead-finder/scripts/leadbook.py" configs`

Then offer what fits: open a run's workbook or dashboard, rate a run (`/lead-finder:rate`), find more leads (`/lead-finder:more`), or run a search again fresh, check its leads again or fill in its yes leads' missing contacts (`/lead-finder:rerun`).
