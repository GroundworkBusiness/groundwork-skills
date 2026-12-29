# The run dashboard

Each run can have a dashboard: a Claude artifact in the user's own account, made from the Data type, showing the run's leads on a map and in a table, and how the run went. The skill ships the page (`assets/dashboard/`). The user's chat creates the artifact once per run, and the data stays current while the run goes on. The user works the leads there, setting a status and notes on each business, and those reach the workbook.

**Joined runs share one.** Runs joined into one list (`leadbook.py join`, or a "more" run with `run.join = "auto"`) have one dashboard, the home run's, built into `HOME/dashboard/` from every run in the list. Every command below, given any run of the list, acts on the home: create the dashboard on the home, and launch one keeper for the list. A member's own dashboard from before it joined is reported once (`HOME/dashboard/retired.json` remembers it): offer to retire it, and delete it only on the user's word.

It needs the claude-artifacts tools. Without them, say so once and go on: the workbook and `summary.md` carry the same leads and numbers.

| Part | What it is | Where it lives |
|---|---|---|
| The page | `index.html`, `app-1.js`, `app-2.js`, `app-3.js` | the skill's `assets/dashboard/`, written into the artifact's store as `files/<name>` |
| The data | nine files `refresh.py` builds from the run folder, or from every run of a joined list | `RUN/dashboard/` (the home's for a list), uploaded to the artifact; `datasets/<id>` points at each upload |
| Status and notes | saved rows the user writes on the page | the artifact's store, `data/worked`; copied into `RUN/dashboard-notes.csv` and the workbook |
| The link | the artifact's slug and URL | `RUN/dashboard/artifact.json`, `state.json` (`link`), and `dashboards.csv` beside the saved configs |

`scripts/dashboard.py` does the bookkeeping: each command prints the artifact calls to make, as JSON, and records what came back. Copy that JSON into the tool call exactly as printed. FILE below is what `db_list` saved with `as_file` true.

## Create it

Once per run, right after the first agents launch, or later when the user asks. It costs the main chat a few calls; the keeper does the heavy part.

1. Call the claude-artifacts `guide` tool with intent `other`. It names the Data type: create one with `create_from_type`, titled `<run name>: leads`, and follow the instructions its result carries. They are the live rules for that type and win over anything here.
2. `python3 SCRIPTS/dashboard.py setup RUN --slug SLUG --url URL`, with the new artifact's slug and link. It keeps the link with the run, in its README and with the saved configs, and prints a `db_write`: send it with the slug.
3. Launch the keeper (next section). Its first round writes the page and loads the data found so far.
4. For a run that is already over, or when the keeper replies `NO ARTIFACT TOOLS`: write the page (below), then refresh it once.

## Write the page

`db_list` the collection `files`, then `python3 SCRIPTS/dashboard.py page RUN --stored FILE`. For each file under `PAGE WRITE`, Read it and send one `db_write` with one op, `{"op": "set", "path": DOC, "data": {"text": THE WHOLE FILE}}`, plus `"ifVersion": N` when it is not null. List `files` again and rerun `page` until it prints `PAGE OK`. The keeper does this at its start; do it yourself only without one, or after a plugin update.

## Keep it current

The `dashboard-keeper` agent keeps the dashboard current in the background, so the main chat stays free. Launch it with `run_in_background`, and a message naming the run folder (RUN), the scripts folder (SCRIPTS) and the slug (SLUG). It waits for the run to change, rebuilds the data, uploads what changed, and copies the user's status and notes into the run every round.

It stops with one word. Handle each:

| Reply | What it means | What to do |
|---|---|---|
| `RUN OVER` | the run ended and the data so far is up | after `finalize`, refresh it once with `--over` so it shows the final list |
| `KEEPER RESTART` | it did 20 rounds and stopped to stay small | launch a fresh keeper with the same message |
| `NO ARTIFACT TOOLS` | the background agent has no artifact tools | refresh it yourself when the user asks for status, and at the end (next section) |
| `PAGE NOT WRITTEN` | the stored page would not match the template | write the page yourself (above), then relaunch |
| `UPLOAD REFUSED` | even the copies `sync` made in this session's folder were refused | run `sync RUN --stage DIR` once yourself, with DIR this session's working folder, and send what it lists; if that is refused too, tell the user the dashboard can't take uploads from this session |
| `NOT AN EDITOR` | the account can read the dashboard but not write it | tell the user; the dashboard stays as it is |
| anything else | a command or a write failed | tell the user in one line, and refresh it yourself at the end |

Launch one keeper per run, and none for a run that is already over: refresh that one once.

## Refresh it once

For `/lead-finder:refresh`, for a finished run, and whenever the keeper is not running.

1. `python3 SCRIPTS/refresh.py RUN`. It rebuilds the nine data files in `RUN/dashboard/` and prints `CHANGED` or `UNCHANGED`.
2. `python3 SCRIPTS/dashboard.py sync RUN`, from this session's working folder. Under `UPLOAD`, call `upload_asset` once with the slug and every file it lists, each as `{"name": NAME, "path": PATH}`. The paths are copies in `lead-finder-upload/` under that folder: `upload_asset` sends only files inside the session's own folders, and an app session can't add `~/.claude/lead-finder` as one.
3. `db_list` the collection `datasets`, then `python3 SCRIPTS/dashboard.py record RUN --urls '{"leads.csv": "/_blob/…", …}' --datasets FILE`, with each file's URL from the upload, and `--over` once the run is finalized. It deletes the copies `sync` made. Send the `db_write` it prints. Delete nothing: the uploads it replaced go on a list for step 6, so the run never stops for a delete prompt.
4. `db_list` the collection `data/worked`, then `python3 SCRIPTS/dashboard.py notes RUN --worked FILE`. It copies the user's status and notes into the run and rebuilds the workbook; under `WRITE BACK`, send the `db_write` it prints.
5. After a plugin update, write the page too, so it matches the new template.
6. At the end of the run only, after the refresh with `--over`: `python3 SCRIPTS/dashboard.py cleanup RUN`. On `NOTHING TO DELETE`, stop. Otherwise tell the user how many old uploads the dashboard no longer uses and that each delete asks them once. Only with their yes, call `delete_asset` with the slug once per id it prints. Left alone, they stay unused.

The keeper's refusals apply here too: an upload refused for its folder needs `sync RUN --stage DIR`, with DIR this session's working folder, and a write refused for its version needs the collection listed again and the command rerun, once.

## Status and notes

The user sets a status (to contact, contacted, replied, meeting set, not a fit, or their own word) and notes on any business, with ✎ in the Leads table. They are saved rows: they stay with the artifact, everyone it is shared with sees them, and only its editors can write them.

- **Into the run.** `notes` writes them to `RUN/dashboard-notes.csv`, one row per business, and `export_xlsx.py` carries them into `notes.csv` and the workbook's Status and Notes columns at every rebuild. A business with several locations gets its note on each.
- **Into a joined list.** `notes` writes each one into every run of the list that holds the business, and into `HOME/combined/dashboard-notes.csv`, then rebuilds each finalized run's workbook and the combined one.
- **Back from the workbook.** A status or note typed in the workbook after the dashboard's goes back to the dashboard at the next `notes`. When both changed, the newer wins and the other is reported.
- **Contact cells typed in the workbook** (an email, a phone, a contact's name) wait in `workbook-edits.csv` for the user's OK: ask which to keep, apply each with `leadbook.py resolve`, then rebuild with `export_xlsx.py --clear-edits`.

## Who sees what

The dashboard starts private to the user. Anyone they share it with can read the page, every uploaded file (every business checked, yes and no, with its contact details) and the saved status and notes; an editor can also change them. Say so when you give the link.

Between `sync` and `record`, copies of the files being sent sit in `lead-finder-upload/` in the session's working folder. Git ignores that folder, and `record` deletes the copies. The uploads a refresh replaces stay in the artifact until `cleanup`, off the page but still stored with it.

## What to tell the user

When it is created, in three lines or fewer: the link, that it fills in as the run goes, and that it starts private to them. At the end of the run: the link, that it is final, how many businesses have a status or notes, and, when `cleanup` lists old uploads, whether to delete them.
