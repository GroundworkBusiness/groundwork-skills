---
description: Run a lead search again fresh, skipping nothing, check its earlier leads again and see what changed, or fill in the contacts its yes leads are missing
argument-hint: "[saved config name or run] [fresh | check: yes or no, levels | contacts]"
---

Use the lead-finder skill's section 8, "Run a search again", on the search the user names: $ARGUMENTS

- **Fresh:** `init NAME --fresh`. Agents search as before and skip nothing from earlier runs, only the config's current customers.
- **Check:** `init NAME --check auto`, with `--decision yes` or `--decision no` and `--levels` (such as `1-2`) when the user wants only some of the earlier businesses. Check agents re-read each business's own site under the config as it is now and decide it again. With the browser on, a site the web tools cannot read goes to a browser agent; with it off, the earlier decision stands and the business is marked unchecked. After `finalize`, show the user `changes.csv` (the workbook's Changes sheet), changed decisions first.
- **Contacts:** for yes leads with no contact page or request form. First `backfill RUN`: it fills them from what the run's agents already logged, keeps the final file from before as `leads-final.before-backfill.csv`, rebuilds the workbook and prints the counts before and after. Show the user the counts. For the yes leads still missing a contact page, offer `init NAME --check RUN --contacts`: check agents read each one's own site for its contact page, contact form, request form and contact details only, `run.budget.contact_reads` reads each, and every decision stands. After `finalize`, show the user the new details in `changes.csv`.

When the user hasn't said which, ask: fresh, check or contacts, and for a check, which decisions and levels. When no search is named, list the saved configs with `configs` and the kept runs with `runs`, and ask which one.
