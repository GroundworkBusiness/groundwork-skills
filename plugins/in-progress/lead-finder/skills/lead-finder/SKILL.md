---
name: lead-finder
description: "Finds business leads that fit criteria the user sets and builds a prospect list. Use when someone wants to find leads, prospects, customers, clients, partners, venues or suppliers that match a description, to run an earlier lead search again for new ones, or to check the leads an earlier search found again. Turns the user's description of their business and of a good lead into one config, runs many background agents over slices of the search by place and angle, with browser agents as a fallback for pages the web tools cannot read, records a sourced yes-or-no decision on every business in one shared CSV, then merges duplicates, puts conflicting details to the user, and builds an Excel workbook and an optional dashboard."
---

# Lead Finder

The user says who they are and who they are looking for. That becomes one config, and the config becomes a run folder: the files every agent reads, a queue of slices, and one shared CSV every agent appends its decisions to. The main chat then works like a small cluster manager: it keeps the agent slots full, refills them as agents finish, hands a stuck agent's work to a new one, and stops when the work runs out or the user says stop. The user oversees: they approve the plan and the pilot, ask for the tally or the leads whenever they like, and say stop when they have enough.

```
setup                    run: the main chat keeps the slots full                    cleanup
config ─► init ─► next ─► launch ─► slice agent: brief ─► search ─► read ─► decide ─► add ─┐
                  ▲                                            │ refused page                │
                  │                                            ▼                             ▼
                  │                         retry queue ─► browser agent: claim ─► add ─► leads.csv
                  │                                                                (append only)
                  └── usage ◄── completion notice        tally · status · show ◄────────────┤
                                                                                             ▼
                                         finalize ─► conflicts to the user ─► leads.xlsx
                                                                                   ▲ status, notes
dashboard (a Claude artifact): created at the first launch, kept current by the dashboard keeper
```

Every command below is `python3 "${CLAUDE_SKILL_DIR}/scripts/leadbook.py" <command>` (on Windows, `py`; where `python3` is not found, `python`).

## Requirements

- **Claude Code v2.1.292 or later**, for subagents launched in the background with their own model and effort (the per-agent effort setting needs that version; where the `haiku` alias resolves to a model without effort levels, `run.effort` has no effect). The agents need their shell tool, WebSearch and WebFetch. WebSearch searches the US only.
- **Python 3.11 or later** for a TOML config (3.9 works with a JSON config). `leadbook.py` uses the standard library only.
- **openpyxl** for the workbook (`python3 -m pip install openpyxl`, or in a virtual environment where the system Python refuses installs).
- **Optional:** the claude-artifacts connector, for the dashboard; the Claude desktop app's built-in browser, for browser agents.

## Files

| File | What it is |
|---|---|
| `scripts/leadbook.py` | The run folder and the agent manager: init, the slice queue and slots, briefs, the shared CSV and its lock, budgets, the browser retry queue, the expand queue, tally, halt, finalize, conflicts, backfill, score, kept runs, and runs joined into one list |
| `scripts/config_fill.py` | Adds each setting a config leaves out, with the template's default and note, so the saved copies list every setting; `init`, `learn` and `save-config` use it |
| `scripts/export_xlsx.py` | The finished run as one formatted workbook, carrying the user's status and notes from the dashboard and from earlier workbooks |
| `scripts/refresh.py` | The dashboard's data: nine files built from the run folder, or from every run of a joined list, mid-run or finished |
| `scripts/dashboard.py` | The bookkeeping between the run and its dashboard: the page, the uploads, and the status and notes |
| `assets/dashboard/` | The dashboard's page (`index.html`, `app-1.js`, `app-2.js`, `app-3.js`) and the datasets it reads |
| `assets/geo/`, `assets/prices.csv` | Public-domain places and boundaries for the map (sources in `assets/geo/NOTICE.md`), and model prices for cost |
| `references/config-template.toml` | Every config field, with its default and what it does |
| `references/examples/` | Three made-up configs from different industries |
| `references/search-playbook.md` | How to fill the search section, what blocks agents, and how the browser agents work |
| `references/agent-prompt.md` | The fixed prompt every agent works from |
| `references/dashboard.md` | How the main chat creates the dashboard, keeps it current and refreshes it |

## Who does what

| Who | Does |
|---|---|
| The user | Describes the business and the lead, approves the plan and the pilot, asks for the tally or the leads any time, says stop, settles conflicts, decides what to keep |
| The main chat | Writes the config, runs `init`, launches and refills agents with `next`, records each one's usage, watches for stuck agents, stops the run, creates the dashboard, builds the workbook, and answers the user throughout. It stays in the main chat so the user sees every step. |
| The manager (`lead-manager`, opt-in) | With `run.manager = "agent"`: launches the agents in waves in place of the main chat, and reports back at each pause or at the end. The main chat then only talks with the user and relaunches it |
| The dashboard keeper (`dashboard-keeper`) | Keeps the run's dashboard current in the background, and copies the status and notes the user sets there into the run |
| Slice agents (`A01`, `A02`, ...) | Work one slice each (a place and a search angle) with WebSearch and WebFetch, or in the browser when the run says so |
| Browser agents (`R01`, `R02`, ...) | Re-read, in the in-app browser, pages the web tools could not read |
| Check agents (`C01`, `C02`, ...) | In a check rerun (section 8), take earlier businesses one at a time and decide each again from its own site; in a contacts rerun, read each earlier yes lead's site for its contacts only; with `expand_decision = "verify"`, decide each other location an expand agent found |
| Expand agents (`E01`, `E02`, ...) | With `collect.expand = "on"`, take each yes business in turn and record its other locations, one row each, with `location` |

## 1. Setup

1. **Find or write the config.** Run `configs` to list saved ones, and offer any that fits. Otherwise write a new one from `references/config-template.toml`, asking only for what the user hasn't said:
   - **My business:** what they offer and to whom, and where they can serve. Required: `business.offer`.
   - **The lead:** what one is, its core criteria, its minus signals and its deal-breakers. Required: `criteria.looking_for` and `criteria.core_criteria` (an older `must_have` reads the same). Agents reason a yes from the core criteria; it does not need every one shown.
   - **Deal-breakers, with care:** a page showing one makes a no, so draft one only when a page can plainly show it and it rules out a sale whatever else is true. Read each one back to the user and ask whether that alone would end the sale. Anything softer becomes a minus signal: a `nice_to_have` with a weight of -1 to -3. Businesses that look like a fit and aren't go in `counter_examples`, with why.
   - **Contact:** every lead has `contact_name` and `contact_title` columns for the person to reach, and `contact_page`, `contact_form`, `request_form` and `other_contacts` columns. Don't add an extra column for them; `init` warns when one looks like it.
   - **Request words:** fill `collect.request_words` from `business.offer`, so agents know which links lead to a form made for what the user offers: a seller's "new vendor", "supplier", "become a supplier"; a performer's "booking", "book us"; a service's "request for proposal", "bids", "vendor registration". A request form is one where the lead invites offers from outside; a page for the lead's own buyers (a wholesale account, a quote for its own work) is not one. Read them back to the user. `collect.contact_words` has a default list (contact, contact us, get in touch, ...); add the words this kind of lead uses. A contact page, an email, a contact form and a request form are the most valuable things an agent finds after the decision itself; the agents look for them on every yes.
   - **Rows and locations:** `collect.one_row_per = "location"` (the template's default) gives each location of a business its own row; `"business"` gives one row per business. With location rows, `collect.expand = "on"` follows each yes business's other locations after the run finds it: `expand_scope` (county, state, country or `*`), `expand_cap` (a number or `*`), `expand_search` (`on` also searches the web for them) and `expand_decision` (`inherit`: each location takes the yes; `verify`: an agent decides each one). Offer it when the user wants every location of a fit, and say each followed location counts against the run's budget.
   - **Size:** when size matters, put it in `[criteria.size]` (min, max, whether it counts the whole organization or the office, and a preferred range) and nowhere else: `init` warns when another field repeats it.
   - **Where:** towns, a radius or online.
   - **Example leads:** 2 to 5 real good customers. Ask for them; they make the best keywords.

   Fill the rest from defaults. Write the business section in the user's own terms.
2. **Sharpen the search** with `references/search-playbook.md`: read the example leads' sites for keywords and fit signals, turn regions into towns, find seed list pages, and set blocked domains. This takes up to 8 searches and fetches, in the main chat.
3. **The config saves itself.** `init` keeps every config it runs in `~/.claude/lead-finder/configs/`, under the config's `name`, so the next run can name it instead of a path. Keep as many as the user likes, one per search. Leave them out of this skill's own folder, which a plugin update replaces. When a saved config of that name already exists and differs, `init` stops before it makes a run folder and prints the diff. Show the user the diff and ask which they want, then run `init` again with:
   - `--save update`: this version replaces the saved one, and the old one goes to `configs/history/`.
   - `--save-as NEW-NAME`: the saved one stays as it is, and this version is saved as a copy named `NEW-NAME`, with `based_on` naming the original.
4. **Check for earlier runs** with `runs`. When earlier runs of this search exist, or the user has a list of leads they already know, offer `--prior auto` (every kept run of this config's name, and of the configs it is a copy of), `--prior RUN` or `--prior leads.csv`. Agents then skip every business those hold and look for new ones. A copy's runs skip what its original's runs checked even without `--prior`; `--fresh` turns that off (section 8).
5. **Check the browser.** The default, `browser = "fallback"`, sends pages the web tools could not read to browser agents. Run ToolSearch for `Claude_Browser`. If no browser tools load, use `--browser off` and tell the user that refused pages will be listed but not re-read. If they do load, tell the user the browser may ask them to approve sites while the run goes. Read the browser section of `references/search-playbook.md` before using `on`.
6. **Choose the agents' model and effort, the slots and the run's length.** Offer each choice and fill in the defaults the user doesn't change:
   - **Model and effort:** Haiku or Sonnet, at low, medium or high effort. Recommend Haiku at low (the cheapest and fastest), or Haiku at medium when a pilot shows agents stopping early. `run.model` and `run.effort` set every agent; `[[run.mix]]` shares the slices between profiles (two entries with `share = 10` give half each, dealt out alternately); a `[[run.slices]]` block pins one slice. A mixed run's tally compares the profiles.
   - **Slots:** 20 agents at once by default, up to 5 of them browser agents. More agents is not always faster: WebFetch's safety check has a limit every agent on the network shares, and too many agents at once can exhaust it for minutes. `run.slots = "*"` starts at 10, grows by 2 while no step hits a shared limit, and backs off to 60% when one does; `run.browser_slots = "*"` follows the pages waiting, up to 5, inside the slots. A number pins them. `--slots` and `--browser-slots` on `init`, or `scale` during the run, change them too.
   - **Run length:** the run ends when its slices run out. `run.agents = "*"` keeps it going: as the slices run out, the main chat adds new ones until the user says stop, asking the user before each batch (`run.new_slices = "ask"`, the default) or adding it and saying so (`"go"`). A `"*"` in `[run.budget]` leaves that number to each agent, which stops once new searches turn up nothing new.
   - **Contact reads:** `run.budget.contact_reads` (1 by default) gives each yes lead that many page reads beyond the agent's fetches, to find its contact page and forms. 0 turns them off.
   - **Check-ins:** the run pauses and asks whether to keep going every 30 minutes (`run.backstop.check_in_minutes`) and after each 10 million agent tokens (`run.backstop.tokens`; the tally's tokens per agent show how many agents that is for this search). `"*"` turns either off, for a long run the user doesn't want interrupted.
7. **Make the run folder:** `init CONFIG --pilot 3 --browser-slots 1` for a search that hasn't run before (one browser agent until the pilot shows the browser takes more), and `init CONFIG` once the user trusts it. `CONFIG` is a config file, or a saved config's name. It writes `business.md` (the business packet: the config's business section, which agents use to judge fit and keep out of every query), `criteria.md` (the criteria packet: what a lead is and how to search for it), `plan.json`, an empty `leads.csv` and `actions.csv`, and `state.json` into a new folder under `~/.claude/lead-finder/runs/` (or `--out DIR`), and prints the slice table. **Tell the user the run folder's full path**: the CSV is written there live. It also prints the **config ID** (`NAME #1a2b3c4d`: the name and the first 8 hex digits of the SHA-256 of the run folder's copy of the config), which every row, the tally, `summary.md` and the workbook carry, so a lead can be traced to the exact config that found it. The saved copies (the run folder's and the saved config) list every setting the template has, so each one shows even when it is off: `init` adds each setting the config leaves out, with its default and its note, and writes any missing `# one of: a | b` note. It never touches the user's own file and changes no value the config sets.
8. **Check the permission mode.** Background agents follow this session's mode. In auto mode, skip this step: auto mode approves the agents' searches, reads and script calls. In default mode, each agent's permission prompts appear in this chat, naming the agent, and 20 agents make many. Give the user these rules to add to `permissions.allow` in their own settings (`~/.claude/settings.json`), since the main chat cannot change its own permissions: `WebSearch`, `WebFetch`, and `Bash(python3 "<the script's full path, as next prints it>" *)`. Answering a prompt with "Yes, and don't ask again" also saves a rule, but it may cover only that one subcommand. The pilot shows whether any prompt still comes through.
9. **Show the plan:** the slices with each one's model and effort, the slots, the browser setting, the check-ins, whether to make a dashboard (offer it when the claude-artifacts tools load), and the most the run can spend, quoting the "Most the slices can spend" line `init` prints under the table. Launch on the user's go, or straight away when they said to.

**Model and speed.** Haiku at low effort is the default: it is fast and cheap, and the agents' work is short reads and quick calls. Sonnet, or a higher effort, costs more per agent; the tally's tokens and agent-minutes per yes, by model and effort, show whether it pays. Fast mode is a setting for the main chat, with its own models and price ([fast mode](https://code.claude.com/docs/en/fast-mode)); the agents do not need it. `run.browser_model` and `run.browser_effort` set the browser agents apart.

## 2. Run: keep the slots full

The main chat has two jobs during a run, and neither waits for the other: **answer the user, and keep the slots full.**

- **Answer, then refill.** When the user asks something mid-run, answer it briefly, then run `next RUN` once before ending the turn and launch what it lists. It launches nothing when no slot is free, so it costs one call; a slot that freed while you were answering is refilled at once. The plugin's prompt hook adds a one-line reminder of each run in progress to every user message.
- **Stay light.** A busy main chat delays every refill: completion notices wait until it's free. Keep answers short during a run. Hand anything that takes more than a few steps (building a dashboard, a deep analysis, a long write-up) to a background agent, or do it after the run.
- **Never poll or sleep.** The notices wake the main chat.
- **The dashboard.** Once the first agents are launched, create the run's dashboard and launch its keeper in the background, as "Create it" in `references/dashboard.md` sets out, and give the user its link. It takes a few calls in the main chat; the keeper then writes the page and the data, and replies only when it stops. Act on its reply as "Keep it current" says.

**Who launches the agents** is `run.manager`:

| `run.manager` | Who launches | Clock time | Use it when |
|---|---|---|---|
| `"main"` (default) | The main chat, one slot at a time as each agent finishes | Fastest | Almost always |
| `"agent"` | A `lead-manager` agent, in waves: it launches a batch in one message, waits for all of them, then launches the next | About 1.5x as long (a wave waits for its slowest agent) | The user wants the main chat entirely free for other work during a long run |

With `"agent"`, run `manager RUN` and launch the one agent it prints, in the background, with its model and effort (`run.manager_model`, `run.manager_effort`). Launch nothing else: `next` refuses to launch from the main chat while the manager runs the loop. When the manager reports back, act on what it reports, exactly as the steps below say for the main chat (`CHECK IN`, `PILOT DONE`, `NEED SLICES`, `BLOCKED`, `RUN COMPLETE`, `RUN OVER`), then run `manager RUN` again if the run goes on. `scale RUN --manager main` takes the loop back to the main chat at any time, and `--manager agent` hands it over. A subagent can launch agents only in the foreground (their notices would otherwise come to the main chat), which is why the manager works in waves.

The steps below are the main chat's loop, with `run.manager = "main"`.

1. **Run `next RUN`.** It lists the agents to launch into the free slots: browser agents first (within the browser slots, when refused pages are waiting), check agents when businesses wait to be checked or verified, expand agents when yes businesses wait for their other locations to be followed, then slices in an order that covers as many places and angles as it can. Launch every one it lists in one message, one Agent tool call each, with exactly what it prints:
   - `subagent_type`: the agent `next` names (`lead-searcher` for web, `lead-reader` for browser) under its plugin's name, such as `"lead-finder:lead-searcher"`, when your list of agent types has it. Otherwise `"general-purpose"`.
   - `run_in_background: true`
   - `model` and `effort` as listed (`haiku` and `low` by default)
   - `description` as listed (`"lead-finder A03 · haiku/low"`), and the one-line `prompt`

   Each agent runs `brief` for its full prompt: the agent prompt, the business packet, the criteria packet and its slice.
2. **On each completion notice,** run `next` again and launch what it lists. With the lead-finder plugin, its stop hook has already recorded the agent's usage. When `next` lists the agent under `Usage not recorded yet` (always, without the plugin), pass the notice's tokens, tool uses and duration to `usage RUN --agent ID --tokens N --tool-uses N --duration-ms N`. When a notice gives no token count, pass `--tokens 0`: the tally leaves zeros out of its token totals. That is the whole loop. Wait for the notices; never poll.
3. **A launch refused with "Concurrent subagent limit reached":** run `requeue RUN --agent ID` (it goes back to the front of the queue), and lower the slots with `scale RUN --slots N` to what this machine allows.
4. **A quiet agent.** `next` and `status` flag an agent with no logged step for `run.stuck_minutes` (5 by default). If it stays quiet, stop it with TaskStop, then `requeue RUN --agent ID`: a new agent (`A07-2`) takes the rest of its budget. Every decision it made is already saved.
5. **Keep the user posted** without asking them anything: a one-line update every few notices (yes leads so far, agents working, slices left), the full `tally` when they ask, and `show RUN` when they want to see the leads.
6. **`SCALED`** (with `slots = "*"`): `next` changed the slots and says why. Mention it in the next update. **`LIMITED`** (with a set number of slots): steps hit a limit every agent shares, so the run is going too fast; run the `scale` command it gives and tell the user in one line. Either way, once the slots are lower, `requeue` each agent that ended with the note `limited` and budget left, so its slice gets finished.
7. **`CHECK IN`:** the run paused for its backstop; working agents finish, and nothing new launches. Ask the user whether to keep going, with the yes leads and tokens so far. On yes, run `resume RUN` and then `next`; on stop, follow section 4.
8. **`NEED SLICES`** (with `agents = "*"`): every planned slice has launched. Propose the next batch inside the search area, which `next` quotes from `business.serves`: a place outside it is not a slice (expand follows a yes business's locations past it). Take first the towns `next` lists that hold yes businesses and that no slice planned, after checking each against the area: the list is not filtered by it; then the best places and angles it lists: nearby towns, related angles, list pages not used yet. With `new_slices = "ask"`, show the batch and wait for the user's go; with `"go"`, add it and say so in one line. Add it with `extend RUN --places "A; B" --angles "x; y"` (add `--seed URL` for list pages, or `--model` and `--effort` to pin the batch); `extend` skips any place and angle already in the plan. Then run `next`.
9. **After a pilot,** `next` prints `PILOT DONE`. Show the tally and `show RUN --yes --limit 10`, and ask whether these are the right kind of leads. If they are, `scale RUN` releases the held slices (add `--slots N` or `--browser-slots N` to change the slots, since the pilot ran with one browser slot) and the loop goes on. If not, fix the config and start a new run.

The loop ends when `next` prints `RUN COMPLETE` (every slice done and, with the browser on, every refused page re-read), `RUN OVER` (a halt or the target) or `PILOT DONE`. `next` exits with code 3 on those three, as agent commands do with `STOP`: that is the normal end, not an error. Other non-zero codes are errors. It pauses, exiting 0, on `CHECK IN` and on `NEED SLICES` with no agent working: both wait for the main chat or the user. `BLOCKED` means queued slices have no slot that can take them: change the slots with `scale`.

## 3. Monitoring

- **`tally RUN`** is the running total: the config ID and run ID; agents working, done, queued and held against the slots; searches and fetches with their average step time and how many were blocked, failed or empty; fetches by tool; the browser retry queue; the most refused domains; businesses checked, yes and no, each with its locations in brackets, and how many locations are yes; the other locations followed, with expand; decisions by method; results by model and effort when the run uses more than one; the places and angles with the most yes leads; emails, phones, websites, addresses, contact pages, contact forms and request forms found on yes leads; clock and agent minutes per yes; tokens in total, per agent and per yes.
- **`status RUN`** gives each agent's state, budget used and results, and how long a quiet one has been quiet.
- **`show RUN`** prints the leads as a table with each decision's reason (`--yes` for yes only, `--raw` for every decision). The CSV itself is `RUN/leads.csv`; show it, or its path, whenever the user asks. It starts with a byte-order mark so Excel opens it cleanly: read it with the encoding `utf-8-sig`, or use `show`.
- **Tokens** come only from completion notices, through `usage`. Step times are the gaps between an agent's logged steps, so they include its thinking. A yes stays unverified until the user rates a sample.

## 4. Stop

When the user says stop, wrap up, or that's enough, or the target is met:

1. Run `halt RUN`. `next` launches nothing more, and every agent stops at its next `tick`, `add` or `claim`, runs `done` and replies.
2. Record the usage of each agent `next` lists under `Usage not recorded yet` as its notice arrives.
3. An agent still running a couple of minutes after its last step is stuck in a long one: stop it with TaskStop. Its decisions so far are already saved.

Slices that never ran stay queued or held in the run folder; `finalize` says how many.

## 5. Cleanup, in the main chat

1. **Finalize:** `finalize RUN`. It merges duplicate rows into one per business, or one per location with location rows (`times_found` keeps the count), and writes `leads-final.csv`, `conflicts.csv`, `metrics.csv`, `agents.csv`, `timeline.csv`, `retries.csv`, `rate-me.csv` and `summary.md`.
   Rows merge by key. The **business key** is the website's domain, else the name with its town and state (never the name alone). A website on a platform many businesses share (a social page, a review or map listing, a link page, an ordering page) keys by the page that names the business, such as `site:facebook.com/acme-dental`; a site builder's subdomain (`acme.square.site`) is the business's own site; a platform link that names no business falls back to the name, town and state, so a whole platform is never one business. Two more rules guard the merge: a business recorded once with its website and once without (same name, town and state) is one business, and a site whose rows name different businesses on pages under it (a directory the platform list doesn't know) splits by name. The **location key** is the business key with the town and state; one business with two different streets in one town makes two locations, and a row with no address joins its business's one located row. Each field takes the first value found, most confident agent first; with location rows, a second email, phone or contact for the same place goes to `other_contacts` instead of a conflict. Every final row carries `business_key`, `location_key`, `found_via` (`search`, or `expand` with the `location_of` it was followed from), `run_id` and `config_id`. A run folder from version 0.1.1 still reads: `tally`, `finalize`, `backfill` and a rerun from it work, keyed as it was.
2. **Settle the conflicts.** Where agents recorded different emails, phones, websites, addresses or a yes against a no for the same business, `summary.md` lists them with the value chosen for now (the most confident agreeing agent's). Put that table in front of the user. For each one they settle, run `resolve RUN --key KEY --field FIELD --value VALUE`, then `finalize` again. Leave the rest as chosen, and say so.
3. **Build the workbook:** `python3 "${CLAUDE_SKILL_DIR}/scripts/export_xlsx.py" RUN` writes `RUN/leads.xlsx`: the yes leads with status and notes columns to work from, every business checked, the conflicts, the summary numbers, the agents, the browser retries and the full log. Each rebuild carries the status and notes the user set on the dashboard or typed in an earlier workbook. When it reports contact cells typed in the workbook, ask the user which to keep, as it says.
4. **Finish the dashboard.** The keeper stops with `RUN OVER` once the run halts, which can be before `finalize`. Once it has replied (or with no keeper), follow "Refresh it once" in `references/dashboard.md`, with `--over`, so the dashboard shows the final list, then its step 6 for the uploads the run replaced. With no dashboard yet, offer to create one. Without the artifact tools, skip it and say so; the workbook and `summary.md` carry the same numbers.
5. **Present:** the tally, the top yes leads, the open conflicts, and the four files to keep with where each is: the config (the run folder's copy and the saved one), the dashboard's link, `leads.xlsx` and `leads-final.csv`. `RUN/README.md` lists them for the user. Then offer:
   - **Rate a sample** (section 6): the user's ratings show how far to trust the run, and they tune the config for the next one.
   - **Run it again** (section 8): for new leads, skipping every business checked so far; fresh, skipping nothing but current customers; or a check of the leads this run found, to decide them again and refresh their details.

## 6. Rate a sample and learn from it, in chat

`finalize` writes `rate-me.csv`: a mix of yes and no decisions across the confidence levels, at least one of each decision and level, with more of the calls most worth a check (a yes at 2 or 3, a no at 1 or 2). It is never rewritten once it holds a rating.

1. **Show five:** `rate RUN` prints the next five unrated rows as a table. Put it in front of the user and ask, for each: a fit, not a fit, or unsure, and why. The user judges the business, not the agents.
2. **Record them:** `rate RUN "1=fit" "2=not: sells only to hospitals" "3=unsure"` (`"4,5=fit"` rates two at once). Show the next five with `--show`. Stop when the user wants to; part of the sample is enough.
3. **Score:** `score RUN` shows how often the user agreed, by decision and level; the yes calls they said are not a fit, and the no calls they said are a fit, each with their why; and whether agreement rises with the level, as it should. It keeps one line per run in `~/.claude/lead-finder/ratings/NAME.csv`, so agreement can be followed from run to run. Give the user the result in a few lines.
4. **Learn:** `learn RUN` lists what the ratings point to and copies the search's saved config to `RUN/config.proposed.toml`. Ask the user which config the edits are for: this search's, another saved one (`learn RUN --into NAME` starts the proposal from that one instead), or a new copy, saved at the end with `--as`. Edit the proposed file with the smallest changes the ratings support: an example lead or a counter-example before a new criterion, a minus signal before a deal-breaker, and a deal-breaker only on the same terms as at setup. Write the user's own words.
5. **Show the diff:** `learn RUN --diff` prints the edits as a diff and checks the config still reads. Show the user the diff, and say in a line why each edit follows from a rating.
6. **Apply only on their yes:** `learn RUN --apply --note "what changed and why"` saves it over the config it was copied from (the old one goes to `configs/history/`), so the next run uses it. `learn RUN --apply --as NEW-NAME --note "..."` saves it as a new copy instead and leaves the original as it is; the copy's runs skip what the original's runs checked. On a no, change the proposed file as they say and show the diff again.

## 7. Keep or discard

- **Runs are kept** in `~/.claude/lead-finder/runs/` (or `$LEAD_FINDER_HOME/runs/`), one folder per run. `runs` lists them with their yes counts and dashboard links.
- **The four files to keep**, which `RUN/README.md` lists for the user:

  | File | What it is | Where |
  |---|---|---|
  | The config | The search: run it again, or start a new one from it | `RUN/config.toml` (or `.json`), and the saved copy the next run uses in `~/.claude/lead-finder/configs/` |
  | The dashboard | The leads on a map and in a table, worked with a status and notes | a Claude artifact in the user's account; its link is in the README, `state.json` and `configs/dashboards.csv` |
  | The workbook | `leads.xlsx`: the leads to work from, with status and notes | the run folder |
  | The lead list | `leads-final.csv`: every business checked, one row each | the run folder |

  The user can copy any of them anywhere; the run folder keeps the originals. Status and notes live in `notes.csv`, so they survive every rebuild.
- **Discard only on the user's word.** `discard RUN` says what would go; `discard RUN --confirm` deletes the folder. The dashboard is a separate artifact: delete it only if the user asks.
- **In a cloud session** the whole machine is temporary. Before the session ends, offer to copy the run folder somewhere lasting, such as one of the user's repos or a download.

## 8. Run a search again

Each way starts from the search's saved config (`init NAME ...`) and makes a new run folder, so earlier runs stay as they were. Pick with the user:

| Way | Command | Agents |
|---|---|---|
| **More:** new leads | `init NAME --prior auto` | Search as before and skip every business, yes or no, that earlier runs of this search (and of the configs it is a copy of) checked |
| **Fresh:** start over | `init NAME --fresh` | Search as before and skip nothing from earlier runs, only the config's current customers |
| **Check:** decide earlier leads again | `init NAME --check auto [--decision yes\|no] [--levels 1-2]` | Re-read each earlier business's own site under the config as it is now, decide it again and refresh its details |
| **Contacts:** find earlier yes leads' contacts | `init NAME --check RUN --contacts` | Read each earlier yes lead missing a contact page or a request form for its contacts only, `run.budget.contact_reads` reads each; every decision stands |

**A check rerun** suits a search whose config changed (after `learn`, say), or a list that has gone stale.

1. **Pick what to check.** `--decision no --levels 1-2` re-reads the doubtful no calls; `--decision yes` refreshes every yes lead's details. With neither, it re-reads every business. `--check RUN` or `--check leads.csv` names the source instead of every kept run. Current customers are left out. `init` prints how many businesses match and how many agents that takes.
2. **Run the loop** of section 2. `next` launches check agents (`C01`, ...); each takes one business at a time with `claim`, reads its own site, and records one decision for it. A site the web tools cannot read goes to a browser agent when the browser is on; with the browser off, the earlier decision stands and the business is marked `unchecked`. The run ends with `RUN COMPLETE` once every business is checked.
3. **Finalize** as in section 5. It also writes `changes.csv`, and the workbook gets a Changes sheet: each business's decision and level before and after, with the details that are new: no to yes first, then yes to no, then businesses with new details, then the rest, and the unchecked last. Put the changed decisions in front of the user first.
4. **Merge it into the master:** `merge MASTER RUN [RUN ...]`, where MASTER is the first run, which keeps the search's list. Try `--dry-run` first: it prints the same report and writes nothing. For each business it finds in the master (by the key the rerun checked, then business key, website, name and town), a newer value fills or replaces a field, and a replaced value is kept in `other_contacts` as `email also: ...`; an empty newer value never blanks one. A newer decision at level 3 or more replaces the master's; below 3 it is listed under decisions to review. What the user settled on the master with `resolve` stands, a field they cleared too: a newer value that differs is not applied but listed under decisions or fields to review, and kept in `merges.json`. (A `resolutions.json` from before 0.1.7 doesn't say which entries an earlier merge wrote, so all of them count as the user's.) A contacts rerun changes no decision. A row whose checked key names one business while its website and name name another is listed as mismatched, and a row that fits no business as unmatched; both are added to `MASTER/merge-unmatched.csv`, which keeps every merge's list, and neither is merged. The changes are `resolve` entries, so a later `finalize MASTER` keeps them. Before writing, it copies the master's final files into `MASTER/before-merge-<time>/`, then runs `finalize` and rebuilds the workbook. It refuses a run it already merged (`merges.json` lists them) unless given `--again`. Put the before and after counts and the decisions and fields to review in front of the user, and apply the ones they accept with `resolve`.

**One list across runs: join.** A "more" run (`--prior`) joins the newest earlier run of its search by itself while `run.join = "auto"` (the default; `"off"` keeps each run apart), and `init` prints `JOINED HOME (run.join = "auto")`. The home is the first run of the list; every later run is a member. `join RUN --to HOME` joins any run by hand, a run of another search included (`--to` may name any run already in the list); `join RUN --undo` takes it out. A check or contacts rerun never joins: `merge` folds it in, and `merge` given any other run names `join` instead.
- **What the list holds:** `HOME/combined/` keeps `leads-final.csv` (one row per location over every run), `leads.xlsx`, `members.csv` (each run, its search, when it joined and how) and `README.md`. `finalize`, `backfill` and `merge` on any run of the list rebuild it, and `combine HOME` rebuilds it by hand.
- **How rows merge:** by location. A contact field takes the newer run's value and keeps the older one in `other_contacts`; an empty value never blanks one. Within one search a newer decision replaces the older one at level 3 or more. Different searches' decisions never merge: `decisions` keeps each search's (`NAME: yes 4; NAME2: no 3`), and the row says yes when any search does. Each row keeps the run and time it was first found; `seen_in_runs` lists every run that found it and `last_found_at` the newest find.
- **Settling:** what the user settled with `resolve` on any run of the list holds in the combined list, after the merge rules: a newer run's over an older's, and `resolve HOME --key KEY --field FIELD --value VALUE` on the home over all. A decision settled on any other run holds in that run's search only, so another search's yes still makes the row a yes. On a run with location rows, the key is a location key.
- **One dashboard:** the list has the home's (`HOME/dashboard/`); `refresh.py` and `dashboard.py` given any run of the list act on the home, and status and notes set there reach each run that holds the business. A member's own dashboard from before it joined is reported once, to retire.

**One business filed under two keys** (once by its website, once by its name and town): `resolve RUN --key A --same-as B` records that they are one, and `finalize` merges A's rows into B, keeping B's key. Fields already settled on A move to B; where B settled the same field, B's value stays and the command prints A's (unless only a `merge` wrote B's: then the user's value on A wins). A key already joined is refused: to make three keys one business, join the third to B. `merge` finds the business by either key.

**Fill in contacts a run missed.** First `backfill RUN`: from what the run's agents already logged, it fills each final row's blank `contact_page` and `request_form` from pages on the lead's own site that its sources list or its agents read, and `locations_total` from the `locations` note, then rebuilds the workbook. A contact page's path names a contact word (`/contact-us`). A request form's path names a request word together with a form word (form, apply, application, request, inquiry, enquiry, signup, submit, become: `/vendor-application`, `/become-a-supplier`), or a whole request phrase (`/new-vendor`, `/request-a-quote`, `/request-for-proposal`), from `collect.request_words` and a default list; a path with a request word alone (`/vendors`) is an ordinary page. The locations total is a bare number (`3`), a number leading the note (`4: ...`) or a number before a word such as stores or locations (`three locations`), read up to the note's first `;` or `)`; a number above 500 or that looks like a year counts for nothing. It keeps the file from before as `leads-final.before-backfill.csv` and prints, for each field, the yes rows filled before and after. For the yes rows still missing a contact page, offer the contacts rerun above; its `finalize` writes `changes.csv` with the details that are new.

## Rules

- Record every decision, yes or no, with the URLs it rests on. A field comes from a page that was read, or stays blank. Every row says how it was gathered: `method` (web, browser or retry) and `tools` (the tool that read each source).
- Collect only contact details a business publishes for business contact. Never build an email address from a pattern, and never guess a URL: a contact page, contact form or request form is one an agent read, or saw linked on the business's own site. `add` refuses one that is neither on the lead's own site nor among its sources.
- Gather only. The skill never sends, submits or contacts anyone; outreach is the user's call.
- Keep "My business" out of every search query. Queries go to an outside search service.
- Keep `known_answers` out of the agents' prompts (`brief` leaves them out) and out of the example leads, so the score means something.
- Configs, packets and results stay on the user's machine or in their own repos. Examples in this skill are made up.

## Fallbacks

| When | Do |
|---|---|
| No subagents on this host | Run the slices one after another in the main chat, with the same commands |
| A TOML config on Python older than 3.11 | Write the config as JSON, with the same fields |
| Launches refused at the concurrency limit | `requeue` the refused agent and `scale --slots` down |
| An agent goes quiet | TaskStop, then `requeue`: a new agent takes the rest of its budget |
| The search finds few candidates | Add seed list pages and towns; check the keywords against an example lead's own words |
| Agents stop early with budget left | Raise `run.effort` to medium, or mix low and medium to compare |
| Many fetches come back `blocked` or `empty` | Keep the browser on `fallback` so browser agents re-read them, and block those domains next run |
| A browser agent finds no browser tools | It stops with the note `no browser tools`; run `scale RUN --browser off` and tell the user |
| The main chat loses the loop while answering the user | The prompt hook's reminder names the run; run `next RUN` once and launch what it lists |
| The manager agent can't launch agents (no Agent tool for it on this host) or stops reporting | `scale RUN --manager main` and run the loop from the main chat |
| A run under the manager needs a browser agent it can't give browser tools | The browser agent stops with `no browser tools`; the manager turns the browser off and reports it. To keep the browser, `scale RUN --manager main` |
| A check rerun can't read a business's site | A browser agent re-reads it when the browser is on; otherwise its earlier decision stands, marked `unchecked` in `changes.csv` |
| `init` says a saved config of that name differs | Show the user the diff; run `init` again with `--save update` or `--save-as NEW-NAME` |
| Yes leads without a contact page or request form | `backfill RUN` from the logs, then `init NAME --check RUN --contacts` for the rest |
| A run folder from version 0.1.1 | It reads as it is: `tally`, `finalize`, `backfill` and the reruns work, and the final file gains the new columns |
| A run folder from before the 1 to 5 confidence key | This version can't read it: start a new run of its search; `discard` it once the user says so |
| No openpyxl | `python3 -m pip install openpyxl`; the CSVs in the run folder hold the same data |
| No artifact connector | Skip the dashboard; the workbook and `summary.md` carry the analytics |
| The keeper replies `NO ARTIFACT TOOLS`, or stops on an error | Refresh the dashboard yourself when the user asks for status and at the end ("Refresh it once" in `references/dashboard.md`) |
| An upload is refused for its folder | `dashboard.py sync RUN --stage DIR`, with DIR this session's working folder, then send what it lists ("Refresh it once" in `references/dashboard.md`) |
| The dashboard's page is older than the plugin | "Write the page" in `references/dashboard.md`; the saved status and notes stay |
