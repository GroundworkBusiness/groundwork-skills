---
description: Bring a lead-finder run's dashboard up to date now, and copy its saved status and notes into the workbook
argument-hint: "[run folder]"
---

Refresh the dashboard of the lead-finder run the user names: $ARGUMENTS

When none is named, use the run this conversation is working on, or else the newest one `python3 "${CLAUDE_PLUGIN_ROOT}/skills/lead-finder/scripts/leadbook.py" runs` lists.

Follow "Refresh it once" in `${CLAUDE_PLUGIN_ROOT}/skills/lead-finder/references/dashboard.md`. If the run has no dashboard yet, follow "Create it" there first. Then tell the user in three lines or fewer: the dashboard's link, what changed (files uploaded, status and notes copied into the workbook), and anything that was refused.
