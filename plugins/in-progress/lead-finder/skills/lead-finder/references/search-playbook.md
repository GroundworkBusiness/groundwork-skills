# Search playbook

For the main chat in setup: how to turn what the user said into a config that searches well, and what will block the agents. The agents get the short version inside their prompt.

## What matters for web search

Claude's WebSearch tool returns titles and URLs only, searches the US only, takes `allowed_domains` and `blocked_domains`, and has a `standard` and an `extended` mode (its own tool description says so). The rest of this table is search craft: test it against your own runs.

| # | What matters | Why | Config field |
|---|---|---|---|
| 1 | Use the lead's words, not the user's | A search engine matches words on a page. A lead describes itself in its own trade's terms | `search.keywords`, learned from `criteria.example_leads` |
| 2 | Search by category and town | A state or region searches badly; a town or neighborhood works | `search.places` as towns |
| 3 | Lists beat one-at-a-time | One directory or member list can give 50 candidates for one read | `search.seed_sources` |
| 4 | Search finds, a read confirms | Results are a title and a URL, so fit and contacts need a read | budget more fetches than searches (about 3 to 1) |
| 5 | Proof phrases | Words on a lead's page that show a core criterion, or rule it out | `search.fit_signals`, `search.red_flags` |
| 6 | Noise words | Terms that pull in job posts, reviews or how-to articles | `search.negative_keywords` |
| 7 | Domains | Review and social sites crowd results and refuse reads | `search.blocked_domains` |
| 8 | A different query per agent | Agents with the same query get the same ten URLs | `run.split` (grid by default) |
| 9 | Standard mode | Extended costs several times as much | agents always use standard |
| 10 | US only | Leads outside the US come back thin | say so before a non-US run |

## Fill the search section

1. **Keywords from example leads.** When the user gives 2 to 5 example leads, read each one's home and about page (up to 5 fetches, in the main chat). Take the words each uses for what it is ("family dentistry", "commercial roofing"), and the phrases that show a must-have. Those become `keywords` and `fit_signals`. Keep the example leads out of `known_answers`, or the score grades itself.
2. **Places at town level.** Turn "within 40 miles of X" into the towns inside it. A grid split gives each agent one town and one angle, so more towns means more agents can work without overlap.
3. **Seed sources.** Run 1 to 3 searches for list pages: "<category> directory <region>", "<association> member list", "<category> near <town>". Add the pages that list many candidates, and check one loads before you add it.
4. **Blocked domains.** Keep review, social and login-walled sites blocked. Add any site that refused reads on an earlier run (the tally lists them).
5. **Budgets.** Fetches are the real cost. Around 10 searches and 30 fetches an agent suits a town-sized slice. Set `run.totals.target` when the user wants a number of leads rather than a sweep.
6. **Contact and request words.** A lead's email, contact page, contact form and request form are worth almost as much as the decision, so the agents look for them on every yes, through the menu and footer links the `[collect]` words name:
   - `contact_words` (default: contact, contact us, get in touch, reach us, email us, locations, find us): add the words this kind of lead uses, such as "visit us" or "our offices", when an example lead's site uses them.
   - `request_words`: fill these from `business.offer`, by the kind of request the user makes of a lead. Read one or two example leads' menus and footers for the words they really use.

     | The user | Looks for | Words to start from |
     |---|---|---|
     | Sells goods to the lead | a new vendor, supplier or product submission form | "new vendor", "vendor application", "supplier", "become a supplier", "product submission" |
     | Performs at the lead | a booking form | "booking", "book us", "book a show", "performer application", "submissions" |
     | Provides a service to the lead | the lead's own request for proposals, bids or vendor registration page | "request for proposal", "bids", "vendor registration", "procurement" |

   A request form runs the user's way: the lead invites offers from outside. A page for the lead's own buyers runs the other way and is not one, so leave out words that mostly name those: "wholesale" (on a shop's site, an account for buying from the shop) and "request a quote" (a quote for the lead's own work). Read the words back to the user. Leave a word out when it would match any page: "vendor" alone also matches a blog post about vendors, so prefer "new vendor" or "vendor application".

## What blocks the agents

| Where | What happens | What the run does |
|---|---|---|
| WebSearch | No site can refuse it (it runs on Anthropic's side), but it searches the US only, and an account's usage limits apply to every agent at once | a usage limit is logged as `limited`, other errors as `failed`; the tally shows how many |
| WebFetch: its safety check | Before it reads a new site, WebFetch checks the domain with Anthropic. That check has a rate limit every agent on the network shares, and the tool says it "can stay exhausted for minutes". In one run, 20 agents made about 120 reads of new sites in 90 seconds and hit it; 12 agents did not | logged as `limited` and queued for a browser agent; `slots = "*"` backs off, and a set number of slots gets a `LIMITED` warning |
| WebFetch: bot protection | The site answers 403 or a challenge page; some sites refuse AI fetchers by name | logged as `blocked`, one try per site, then queued for a browser agent |
| WebFetch: login walls | Social and professional networks show a sign-in page | blocked domains keep agents off them |
| WebFetch: rate limits | Many agents read one site at once (a shared directory) and get 429 | `seen` and the split spread agents out; logged as `limited` |
| WebFetch: pages drawn by scripts | Maps, location finders and embedded apps load with no text | logged as `empty`; queued for a browser agent to re-read |
| WebFetch: redirects | A read that lands on another host is reported, not followed | the agent reads the new URL once |
| Network policy | In a cloud session, hosts outside the environment's allowlist are refused | logged as `blocked`; the user can widen the allowlist |
| The browser | A search engine may show a captcha when many tabs search from one computer; each site may need the person's approval | logged as `blocked`; `run.browser_slots` keeps browser agents few (5 by default) |

## The browser

Browser agents search and read in the Claude desktop app's built-in browser. Sites see a real browser, so pages drawn by scripts and some bot checks get through. `run.browser` sets how the run uses it:

| Setting | What happens | When |
|---|---|---|
| `fallback` (default) | Slice agents use WebSearch and WebFetch. A page they can't read (`blocked`, `failed` or `empty`) joins a retry queue, and browser agents (`R01`, ...) claim and re-read those pages one at a time. Nothing a web agent missed is lost. | Most runs |
| `on` | Every slice agent searches and reads in the browser. Only `browser_slots` of them run at once, so the run is slower. | Sites the web tools can't read at all |
| `off` | No browser agents. Refused pages are still listed, in `retries.csv`, for a later run. | No desktop app, or the user prefers it |

`next` launches a browser agent once `run.retry_min` pages (3 by default) are waiting, or as soon as any are waiting once the slices are done. Browser agents come out of the same slots as the rest, up to `run.browser_slots`, so with the defaults at least 15 of the 20 slots stay with web agents. `browser_slots = "*"` launches them as pages wait, up to 5, inside the slots. Social and blocked domains never join the retry queue.

It costs more than it looks:

- **Where it works:** only where the built-in browser's tools exist, in the Claude desktop app or a cloud session linked to a computer running it. A slice agent without them falls back to WebSearch and WebFetch and says so; a browser retry agent without them stops with the note `no browser tools`, and the main chat turns the browser off with `scale RUN --browser off`.
- **One computer, one connection.** Every browser agent shares the person's browser and network. Many tabs searching at once can trip a search engine's "unusual traffic" check, which is why browser slots stay few.
- **Approvals.** Depending on the person's settings, each new site may need their approval. Tell them before launch; agents log a site that waits as `blocked` and move on.
- **Their profile.** The browser keeps the person's sign-ins. Agents never sign in and never act through a signed-in account.
- **Terms.** Automated searching and reading can break a site's terms of use, from a browser or not. Keep it to public business pages, and leave social and professional networks blocked.
- **One agent tested, several not yet.** One background browser agent has opened its own tab and read refused pages in the desktop app. Whether several can drive separate tabs of one browser at once is not documented. Start with `--browser-slots 1`, and raise it with `scale` once that works.
