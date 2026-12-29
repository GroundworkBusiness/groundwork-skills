---
description: Turn your ratings of a lead-finder run into proposed config edits, shown as a diff for your approval
argument-hint: "[run folder]"
---

Use the lead-finder skill's section 6, "Rate a sample and learn from it", steps 4 to 6 (learn, show the diff, apply), on the run the user names: $ARGUMENTS

Ask the user which config the edits are for: this search's own, another saved one (`learn RUN --into NAME`), or a new copy (`learn RUN --apply --as NEW-NAME`). Show the diff first, and save only after the user approves it.
