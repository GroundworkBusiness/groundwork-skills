---
description: Run a lead search again for new leads, skipping every business, yes or no, that its earlier runs checked
argument-hint: "[saved config name]"
---

Use the lead-finder skill's section 8, "Run a search again", the **More** way: `init NAME --prior auto` on the search the user names, so its agents skip every business, yes or no, that earlier runs of that search checked. When the search is a copy of another saved config (its `based_on`), its runs skip what the original's runs checked too. With `run.join = "auto"` (the default) the new run joins the earlier runs' list, so the search keeps one lead list and one dashboard: `init` prints `JOINED HOME`, and the skill's "One list across runs: join" says what that changes. Then follow the skill's run and cleanup sections as for any run.

The search to run again: $ARGUMENTS

When none is named, list the saved configs with `configs` and the kept runs with `runs`, and ask which one.
