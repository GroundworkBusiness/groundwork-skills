---
description: Show a lead-finder run's running tally
argument-hint: "[run folder]"
---

Show the tally of the lead-finder run the user names: $ARGUMENTS

When none is named, use the run this conversation is working on, or else the newest one `python3 "${CLAUDE_PLUGIN_ROOT}/skills/lead-finder/scripts/leadbook.py" runs` lists. Run `python3 "${CLAUDE_PLUGIN_ROOT}/skills/lead-finder/scripts/leadbook.py" tally RUN` and give the user the yes businesses and locations so far, how many have a contact page or a request form, the agents working, the slices left and the tokens used, in five lines or fewer.
