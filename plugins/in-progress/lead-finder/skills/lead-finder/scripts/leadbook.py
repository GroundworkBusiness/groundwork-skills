#!/usr/bin/env python3
"""leadbook: the run folder and agent manager behind the lead-finder skill.

One config file in, one run folder out. The run folder holds the files every
agent reads (the business packet, the criteria packet and the plan of slices),
the queue of slices waiting for an agent, the one CSV every agent appends its
decisions to, a log of every search and fetch, and the queue of pages the web
tools could not read, which browser agents retry. Writes take a file lock, so
many agents can record at once without garbling a row.

The main chat runs the agents like a small cluster: `next` says which agents to
launch into the free slots; the main chat launches them, records each finished
agent's usage, and runs `next` again until the run is complete.

Standard library only. A TOML config needs Python 3.11 or later (tomllib); a
JSON config works on Python 3.9 or later.

Agents run:
  brief RUN --agent ID            print the agent's full prompt (marks it working)
  seen RUN [--grep TEXT]          list every business checked so far, earlier runs' included
  tick RUN --agent ID --kind search|fetch --outcome ok|blocked|failed|empty [--via web|browser] [--contact]
                                  log one search or fetch, after it ran; --contact marks a read for a yes
                                  lead's contact page, contact form or request form
  add RUN --agent ID --decision yes|no|keep --confidence N --name NAME ...
                                  record one decision (keep: a contacts rerun keeps the earlier one)
  claim RUN --agent ID            browser retry agents: take the next page to re-read;
                                  check agents: take the next business to decide (again);
                                  expand agents: take the next yes business whose other locations to follow
  location RUN --agent ID --address TEXT --sources "URL" ...
                                  expand agents: record one other location of the business claimed
  done RUN --agent ID [--note TEXT]
                                  mark the agent finished

The main chat runs:
  init CONFIG [--out DIR] [--pilot N] [--prior RUN|CSV|auto] [--browser off|fallback|on]
       [--slots N|"*"] [--browser-slots N|"*"] [--save update | --save-as NAME]
       [--fresh | --check RUN|CSV|auto [--decision yes|no] [--levels 1-2] [--contacts]]
                                  make a run folder from a config (a file, or a saved config's
                                  name), save the config with its option notes, print the plan and
                                  the config ID; --fresh skips nothing from earlier runs, --check
                                  decides earlier businesses again, --check --contacts only reads
                                  earlier yes leads' contact pages and forms, keeping each decision
  plan RUN                        print the slices and where each stands
  next RUN [--json]               the agents to launch now, into the free slots; scales slots = "*",
                                  pauses for check-ins, asks for new slices when agents = "*"
  scale RUN [--slices N|all] [--slots N|"*"] [--browser-slots N|"*"] [--browser MODE]
                                  release held slices after a pilot, or change the slots
  extend RUN --places "A; B" --angles "x; y" [--seed URL] [--model M] [--effort E]
                                  add slices to the plan (agents = "*")
  resume RUN                      keep going after a check-in
  requeue RUN --agent ID          put a refused launch back, or hand a stuck agent's rest on
  tally RUN [--json]              the running totals
  status RUN                      each agent: state, budget used, results, quiet minutes
  show RUN [--yes] [--raw] [--limit N]
                                  the leads as a table, for the user
  usage RUN --agent ID --tokens N [--tool-uses N] [--duration-ms N]
                                  record what a finished agent's notice reports
  halt RUN [--reason TEXT]        stop every agent at its next step
  finalize RUN [--sample N]       merge duplicates; write the final files
  backfill RUN                    a finished run: fill the contact page, request form, locations total,
                                  keys and IDs from what its agents logged; rebuild the final files
  resolve RUN --key KEY --field FIELD --value VALUE
                                  settle one conflict the user decided
  resolve RUN --key A --same-as B record that keys A and B are one business: finalize groups A's rows
                                  under B
  join RUN --to HOME [--undo]     put RUN in HOME's list (HOME may be any run in it): HOME/combined/ and HOME's
                                  dashboard hold one row per location over every run in the list; --undo takes
                                  RUN out again. A run with --prior joins the newest earlier run of its search by
                                  itself while run.join = "auto"
  combine HOME                    rebuild HOME/combined/ (leads-final.csv, leads.xlsx, members.csv); finalize on any
                                  run in the list does it
  merge MASTER OTHER_RUN ... [--dry-run] [--again]
                                  fold finalized check reruns into the master run: newer details win and
                                  the old ones go to other_contacts, decisions move at level 3 or more;
                                  written as resolve entries, then finalize and the workbook
  rate RUN [N=fit|not|unsure[: why] ...] [--show] [--count 5]
                                  record the user's ratings; show the next rows to rate
  score RUN                       how often the user agreed, by decision and level
  learn RUN [--into NAME] [--diff | --apply [--as NAME] --note TEXT]
                                  ratings into proposed config edits, a diff, then the save
                                  (over the config, or as a new copy with --as)
  link RUN --dashboard URL        keep the dashboard's link with the run
  runs / discard RUN --confirm    list kept runs / delete one the user wants gone
  save-config CONFIG [--name NAME] / configs
                                  keep a config for next time (init does this too) / list them

A "*" in the config's run settings hands that number over: slots and browser_slots to the
scaling rule in `next`, agents to new slices the main chat adds, and a budget field to the
agent, which decides when its slice is used up.

Exit codes: 0 done, 2 bad input, 3 stop (this agent, or the run, is finished).
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_fill  # noqa: E402  (adds the template's settings a config leaves out)

try:  # POSIX
    import fcntl
except ImportError:  # Windows
    fcntl = None

SCRIPT = Path(__file__).resolve()
SKILL_DIR = SCRIPT.parents[1]
AGENT_PROMPT = SKILL_DIR / "references" / "agent-prompt.md"

EXIT_BAD = 2
EXIT_STOP = 3

CONTACT_COLUMNS = ["name", "website", "email", "phone", "address", "locations", "contact_name", "contact_title"]
LINK_COLUMNS = ["contact_page", "contact_form", "request_form"]  # URLs of pages on, or linked from, the lead's site
# Every lead's own columns, in order: CONTACT_COLUMNS (all a 0.1.1 run folder has) and the ones added after them.
LEAD_COLUMNS = ["name", "website", "email", "phone", "address", "locations", "locations_total", "contact_name",
                "contact_title", "contact_page", "contact_form", "request_form", "other_contacts"]
DECISION_COLUMNS = ["decision", "confidence", "reason", "sources", "method", "tools", "agent", "checked_at"]
# Filled by leadbook, never by an agent: which business and location a row is, how it was found, and the run.
KEY_COLUMNS = ["business_key", "location_key", "found_via", "location_of", "run_id", "config_id"]
FINAL_TAIL = ["decision", "confidence", "times_found", "votes", "conflicts", "found_before", "reason", "sources",
              "method", "tools", "found_by", "checked_at"]
RATE_COLUMNS = ["n", "name", "website", "decision", "confidence", "reason", "contact_name", "contact_title",
                "sources", "found_by", "user_says", "why"]  # the extra columns go before user_says
ACTION_COLUMNS = ["time", "agent", "kind", "outcome", "seconds", "tool", "note"]
RETRY_COLUMNS = ["url", "outcome", "from_agent", "lead", "status", "by", "result", "queued_at"]
OUTCOMES = ("ok", "blocked", "failed", "empty", "limited")
REFUSED = ("blocked", "failed", "empty")  # the site's doing: refused, broken, or blank without a browser
# limited: a limit shared by every agent refused the step (WebFetch's rate-limited safety check, a 429,
# a search usage limit). It says the run is going too fast, not that the site is closed.
RETRY_OUTCOMES = REFUSED + ("limited",)
KINDS = {"search": "searches", "fetch": "fetches"}
SPLITS = ("grid", "by_place", "by_angle", "same")
MODES = ("web", "browser")
BROWSER = ("off", "fallback", "on")
ACTIVE = ("launched", "working")
ENDED = ("done", "replaced")
TOOL_NAMES = {"web": {"search": "WebSearch", "fetch": "WebFetch"},
              "browser": {"search": "in-app browser", "fetch": "in-app browser"}}
FROM_RESULTS = {"web": "WebSearch result", "browser": "browser search result"}
MODELS = ("haiku", "sonnet")
EFFORTS = ("low", "medium", "high")
NEW_SLICES = ("ask", "go")
JOINS = ("auto", "off")  # run.join: a "more" run joins the earlier run of its search, or keeps its own list
MANAGERS = ("main", "agent")  # who runs the agent loop: the main chat, or a lead-manager agent in waves
STAR = "*"  # in the config: the main chat, or the agent, decides this number
# The confidence key every agent uses, word for word: how well the evidence supports the decision, yes or no.
CONFIDENCE_KEY = {
    5: ("Stated", "the business's own site plainly states every fact the decision rests on"),
    4: ("Shown", "every fact is backed by a page you read, but at least one comes from another source, or the "
                 "business's own pages show it without saying it outright"),
    3: ("Inferred", "the decision rests on a reasonable reading of indirect signs, or sources disagree and you "
                    "took the more credible one"),
    2: ("Unchecked", "a fact the decision needs couldn't be checked: its page was refused, empty or silent, so "
                     "the decision is your best guess"),
    1: ("Unread", "no page read: decided from a search result or the name alone. Never for a yes"),
}
NICE_WEIGHTS = (-3, -2, -1, 1, 2, 3)
CONTACT_WORDS = re.compile(r"contact|decision.?maker|owner.?name", re.I)
SIZE_KEYS = ("min", "max", "counts", "prefer_min", "prefer_max", "prefer_weight")
SIZE_COUNTS = ("organization", "office")
SIZE_COLUMNS = ["staff", "staff_evidence"]
SIZE_WORDS = re.compile(r"\b(staff|employees?|headcount|head count|workforce|sole proprietor)\b", re.I)

# slots = "*": the script scales the slots between these, and says why each time. Only `limited` steps (a limit
# every agent shares) move the slots: a site refusing a read says nothing about the run's pace.
AUTO_SLOTS_START = 10
AUTO_SLOTS_STEP = 2       # grow by this many at a time
AUTO_SLOTS_MIN = 2
SLOT_CAP = 20             # the most agents at once that slots = "*" scales up to
BROWSER_CAP = 5           # the most browser agents at once that browser_slots = "*" allows
AUTO_WINDOW = 20          # searches and fetches with no `limited` before the slots grow
AUTO_GROW_MINUTES = 1     # and at least this long since the last change
AUTO_SHRINK_AT = 2        # this many `limited` steps shrink the slots (a fixed number gets a warning)
AUTO_SHRINK_TO = 0.6      # to this share of the slots
AUTO_HOLD_MINUTES = 3     # then judge nothing for this long: the limit "can stay exhausted for minutes"
NOMINAL_RETRY_READS = 15  # how many pages a browser agent with no set budget is counted on to cover
READS_PER_CHECK = 2       # a check agent reads about two pages of each business it checks again
NOMINAL_CHECKS = 15       # how many businesses a check agent with no set read budget is counted on to cover
CHANGE_FIELDS = ("website", "email", "phone", "address", "contact_name", "contact_title", "contact_page",
                 "contact_form", "request_form", "locations_total")
READS_PER_EXPAND = 3      # an expand agent reads about three pages for each business whose locations it follows
NOMINAL_EXPANDS = 5       # how many businesses an expand agent with no set read budget is counted on to cover
KEYS_VERSION = 2          # 2: business = website domain, else name + town + state; location = business + town + state
DEFAULT_CONTACT_WORDS = ["contact", "contact us", "get in touch", "reach us", "email us", "locations", "find us"]
DEFAULT_COLLECT = {"one_row_per": "location", "extra_columns": [], "contact_words": DEFAULT_CONTACT_WORDS,
                   "request_words": [], "expand": "off", "expand_search": "off", "expand_scope": "country",
                   "expand_cap": 10, "expand_decision": "inherit"}

# Every setting with a set list of values, said once. check_config validates against these, init writes them
# into the saved copies of a config as `# one of: ...` notes, and the template carries the same notes.
OPTIONS = {
    "collect.one_row_per": ("business", "location"),
    "collect.expand": ("on", "off"),
    "collect.expand_search": ("on", "off"),
    "collect.expand_scope": ("county", "state", "country", STAR),
    "collect.expand_decision": ("inherit", "verify"),
    "run.model": MODELS,
    "run.effort": EFFORTS,
    "run.browser": BROWSER,
    "run.browser_model": ("",) + MODELS,
    "run.browser_effort": ("",) + EFFORTS,
    "run.new_slices": NEW_SLICES,
    "run.split": SPLITS,
    "run.manager": MANAGERS,
    "run.join": JOINS,
    "run.manager_model": MODELS,
    "run.manager_effort": EFFORTS,
    "run.mix.model": MODELS,
    "run.mix.effort": EFFORTS,
    "run.slices.mode": MODES,
    "run.slices.model": MODELS,
    "run.slices.effort": EFFORTS,
    "criteria.size.counts": SIZE_COUNTS,
    "criteria.size.prefer_weight": (1, 2, 3),
    "criteria.nice_to_have.weight": NICE_WEIGHTS,
}
# Settings that take a whole number or "*" (the agent, or the run's scaling rule, decides), and plain numbers.
NUMBER_OR_STAR = ("run.agents", "run.slots", "run.browser_slots", "run.budget.searches", "run.budget.fetches",
                  "run.budget.max_leads", "run.retry_budget.searches", "run.retry_budget.fetches",
                  "run.retry_budget.max_leads", "run.totals.searches", "run.totals.fetches", "run.totals.target",
                  "run.backstop.check_in_minutes", "run.backstop.tokens", "collect.expand_cap")
NUMBERS = ("run.budget.contact_reads",)


def option_text(values) -> str:
    return " | ".join("blank" if v == "" else str(v) for v in values)


def build_notes() -> dict:
    """The note each setting's line carries, by its dotted path."""
    notes = {path: f"one of: {option_text(values)}" for path, values in OPTIONS.items()
             if path != "criteria.nice_to_have.weight"}
    notes["criteria.nice_to_have"] = f"weight: one of: {option_text(OPTIONS['criteria.nice_to_have.weight'])}"
    notes.update({path: "a number | *" for path in NUMBER_OR_STAR})
    notes.update({path: "a number" for path in NUMBERS})
    return notes


NOTES = build_notes()

DEFAULT_RUN = {
    "model": "haiku",
    "effort": "low",
    "browser_model": "",
    "browser_effort": "",
    "manager": "main",
    "manager_model": "sonnet",
    "manager_effort": "medium",
    "join": "auto",
    "mix": [],
    "agents": 0,
    "new_slices": "ask",
    "slots": 20,
    "browser": "fallback",
    "browser_slots": 5,
    "browser_search_url": "https://duckduckgo.com/html/?q={query}",
    "retry_min": 3,
    "stuck_minutes": 5,
    "split": "grid",
    "output_dir": "",
    "prior_runs": [],
    "budget": {"searches": 10, "fetches": 30, "max_leads": 25},
    "retry_budget": {"searches": 5, "fetches": 15, "max_leads": 25},
    "totals": {"searches": 0, "fetches": 0, "target": 0},
    # "*" turns either check off.
    "backstop": {"tokens": 10_000_000, "check_in_minutes": 30},
}

# Hosts that carry many businesses on one domain. A lead on one of these is
# keyed by host plus the first path segment, never by the host alone.
# Platforms many businesses share: the platform's domain is not a business's own site. On these the first
# path segment names the business (facebook.com/acme-dental) ...
PLATFORM_HOSTS = (
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "yelp.com", "google.com", "g.page", "goo.gl",
    "linktr.ee", "x.com", "twitter.com", "tiktok.com", "youtube.com", "etsy.com", "nextdoor.com", "bbb.org",
    "yellowpages.com", "mapquest.com", "tripadvisor.com", "toasttab.com", "square.site", "business.site",
    "squareup.com", "clover.com", "doordash.com", "grubhub.com", "ubereats.com", "opentable.com", "resy.com",
    "eventbrite.com", "foursquare.com", "manta.com", "angi.com", "houzz.com", "thumbtack.com", "zocdoc.com",
    "healthgrades.com", "linkin.bio", "beacons.ai", "carrd.co", "wixsite.com", "godaddysites.com", "weebly.com",
    "localharvest.org", "chamberofcommerce.com", "alignable.com", "superpages.com", "citysearch.com", "hotfrog.com",
    "cylex.us.com", "brownbook.net", "ezlocal.com", "merchantcircle.com", "showmelocal.com", "bizapedia.com",
    "opencorporates.com", "buzzfile.com", "dnb.com", "zoominfo.com", "birdeye.com", "porch.com", "groupon.com",
    "instacart.com", "seamless.com", "postmates.com", "untappd.com", "allevents.in", "patch.com", "bing.com",
    "yahoo.com", "apple.com", "waze.com", "amazon.com", "ebay.com", "faire.com", "wholesaleinbound.com",
    "wordpress.com", "blogspot.com", "myshopify.com", "webflow.io", "squarespace.com", "jimdosite.com",
)
# ... and on these site builders a subdomain does (acme.square.site), while the bare platform names none.
BUILDER_HOSTS = ("square.site", "business.site", "wixsite.com", "godaddysites.com", "weebly.com", "wordpress.com",
                 "blogspot.com", "myshopify.com", "webflow.io", "squarespace.com", "jimdosite.com", "carrd.co")
SHARED_HOSTS = PLATFORM_HOSTS
# Path segments on a platform that name a kind of page, not a business: skipped to find the one that does.
GENERIC_SEGMENTS = {"pages", "pg", "page", "biz", "maps", "place", "places", "search", "company", "companies",
                    "people", "in", "groups", "group", "business", "businesses", "local", "order", "online", "menu",
                    "shop", "store", "stores", "l", "p", "s", "m", "r", "u", "url", "dir", "profile", "profiles",
                    "profile.php", "home", "about", "e", "events", "v", "watch", "channel", "c", "user", "reviews",
                    "restaurant", "restaurants", "listing", "listings", "us", "en", "en-us", "share"}
# Sites a browser agent never opens: sign-in walls, and the person's own accounts.
SOCIAL_HOSTS = ("facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "tiktok.com",
                "nextdoor.com")
# Review, social and sign-in sites: they crowd results and refuse reads. Used when a
# config sets no search.blocked_domains of its own.
DEFAULT_BLOCKED = ["yelp.com", "facebook.com", "linkedin.com", "instagram.com"]
NAME_NOISE = re.compile(r"\b(the|inc|llc|ltd|co|corp|corporation|company|pllc|pc)\b")


# ---------------------------------------------------------------- helpers

def fail(message: str, code: int = EXIT_BAD) -> None:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def stop(message: str) -> None:
    print(f"STOP: {message}")
    sys.exit(EXIT_STOP)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_time(text: str):
    try:
        return dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def seconds_between(start: str, end: str):
    a, b = parse_time(start), parse_time(end)
    return round((b - a).total_seconds(), 1) if a and b else None


def minutes_since(moment: str):
    then = parse_time(moment)
    if not then:
        return None
    return round((dt.datetime.now(dt.timezone.utc) - then).total_seconds() / 60, 1)


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def one_line(text) -> str:
    return " ".join(str(text if text is not None else "").split())


def as_list(value) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    return [value]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "run").lower()).strip("-")[:40] or "run"


def cell(text) -> str:
    """A value made safe for one markdown table cell."""
    return one_line(text).replace("|", "/")


def is_star(value) -> bool:
    return isinstance(value, str) and value.strip() == STAR


def count_or_star(value, what: str, low: int = 0):
    """A whole number, or None for "*" (no set number)."""
    if is_star(value):
        return None
    try:
        return max(low, int(value or 0))
    except (TypeError, ValueError):
        fail(f'{what} must be a whole number or "*", not {value!r}')


def limit_text(value) -> str:
    return STAR if value is None else str(value)


def left_of(budget: dict, field: str, used: int):
    """What is left of one budget field, or None when it has no set number."""
    cap = budget.get(field)
    return None if cap is None else int(cap) - used


def profile_name(model: str, effort: str) -> str:
    return f"{model}/{effort}"


def option_problem(path: str, value, where: str = "") -> list:
    """A problem when a setting's value is not one of its listed options (OPTIONS), else none."""
    allowed = OPTIONS[path]
    if isinstance(value, bool) or not isinstance(value, (str, int, float)) or value not in allowed:
        shown = ", ".join("blank" if v == "" else str(v) for v in allowed)
        return [f"{where or path} must be one of {shown}, not {value!r}"]
    return []


def check_profile(model, effort, where: str, table: str = "run") -> list:
    return (option_problem(f"{table}.model", model, f"{where} model")
            + option_problem(f"{table}.effort", effort, f"{where} effort"))


def site_key(url: str) -> str:
    """The domain a website belongs to, or '' when it names no usable site."""
    u = (url or "").strip().lower()
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", u)
    host, _, path = u.partition("/")
    host = host.split("@")[-1].split(":")[0].strip(".")
    if host.startswith("www."):
        host = host[4:]
    if "." not in host or " " in host:
        return ""
    for shared in PLATFORM_HOSTS:
        if host == shared or host.endswith("." + shared):
            if host != shared and shared in BUILDER_HOSTS:
                return host  # acme.square.site: the subdomain is the business's own site
            return platform_page(shared, path)
    return host


def platform_page(platform: str, path: str) -> str:
    """A business's page on a shared platform: 'platform/first segment that names it' (facebook.com/acme-dental),
    or '' when the link names none (the platform's home page, a search, a map with no place)."""
    path, _, query = path.partition("?")
    for segment in path.split("#")[0].split("/"):
        segment = segment.strip()
        if segment and segment not in GENERIC_SEGMENTS and not segment.startswith("@"):
            return f"{platform}/{segment}"
    ident = re.search(r"(?:^|&)(c?id)=([^&#]+)", query)
    return f"{platform}/{ident.group(1)}={ident.group(2)}" if ident else ""


def domain_of(url: str) -> str:
    """The host a URL is on, without www: a platform's own domain included."""
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (url or "").strip().lower())
    host = u.split("/")[0].split("?")[0].split("#")[0].split("@")[-1].split(":")[0].strip(".")
    host = host[4:] if host.startswith("www.") else host
    return host if "." in host and " " not in host else ""


def same_site(url: str, website: str) -> bool:
    """Whether a page belongs to the lead's own site: its domain or a subdomain; when the lead's site is a page on a
    shared platform, that page only."""
    own, page = site_key(website), site_key(url)
    if not own or not page:
        return False
    if "/" in own or "/" in page:
        return own == page
    return page == own or page.endswith("." + own) or own.endswith("." + page)


def url_key(url: str) -> str:
    """One page, whatever its scheme, www or trailing slash."""
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (url or "").strip().lower()).split("#")[0]
    if u.startswith("www."):
        u = u[4:]
    return u.rstrip("/")


def first_url(text: str) -> str:
    """The URL in a tick's note: the first http(s) link, else the first word if it names a site."""
    text = (text or "").strip()
    match = re.search(r"https?://\S+", text)
    if match:
        return match.group(0).rstrip(".,;)")
    word = text.split()[0] if text else ""
    return word if site_key(word) else ""


def on_host(domain: str, hosts) -> bool:
    return any(domain == h or domain.endswith("." + h) for h in hosts)


def name_key(name: str) -> str:
    return " ".join(NAME_NOISE.sub(" ", norm(name)).split())


COUNTRY_WORDS = {"usa", "us", "u s", "u s a", "united states", "united states of america", "america", "canada",
                 "uk", "u k", "united kingdom", "great britain", "england", "scotland", "wales", "ireland",
                 "australia", "new zealand", "mexico"}
POSTAL = re.compile(r"\b(\d{5}(-\d{4})?|[a-z]\d[a-z] ?\d[a-z]\d|[a-z]{1,2}\d[a-z\d]? ?\d[a-z]{2}|\d{4})\b", re.I)
STATE_NAMES = {  # US states and Canadian provinces by name, so "Illinois" and "IL" make one key
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co",
    "connecticut": "ct", "delaware": "de", "district of columbia": "dc", "florida": "fl", "georgia": "ga",
    "hawaii": "hi", "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks",
    "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md", "massachusetts": "ma", "michigan": "mi",
    "minnesota": "mn", "mississippi": "ms", "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv",
    "new hampshire": "nh", "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn", "texas": "tx",
    "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa", "west virginia": "wv",
    "wisconsin": "wi", "wyoming": "wy", "alberta": "ab", "british columbia": "bc", "manitoba": "mb",
    "new brunswick": "nb", "newfoundland and labrador": "nl", "nova scotia": "ns", "ontario": "on",
    "prince edward island": "pe", "quebec": "qc", "saskatchewan": "sk",
}


STATE_CODES = set(STATE_NAMES.values())


def leading_state(text: str) -> str:
    """The state a text starts with, by code or name, or '' when it starts with none: what follows it is an
    agent's note."""
    words = text.split()
    if words and words[0] in STATE_CODES:
        return words[0]
    for n in (4, 3, 2, 1):
        if " ".join(words[:n]) in STATE_NAMES:
            return STATE_NAMES[" ".join(words[:n])]
    return ""


def place_of(address: str) -> tuple:
    """The town and state (or province, or region) an address names, as ('town', 'state'); '' when unknown. Notes an
    agent wrote into the address (in parentheses, or after the state) and a trailing phone number are left out."""
    address = re.sub(r"\([^)]*\)?", " ", address or "")
    parts = [p.strip() for p in address.split(",") if p.strip()]
    while parts and (norm(parts[-1]) in COUNTRY_WORDS or not re.search(r"[a-z]", parts[-1], re.I)):
        parts.pop()
    if not parts:
        return "", ""
    last = norm(POSTAL.sub(" ", parts[-1]))
    town = norm(parts[-2]) if len(parts) >= 2 else ""
    if re.match(r"^\d", town):  # the part before is a street: the last part holds the town and the state
        town = ""
    if not town:  # "Town ST": split off a two-letter state; anything else is the town alone
        m = re.match(r"^(.*[a-z].*?) ([a-z]{2})$", last)
        if not m:
            m = re.match(r"^(.*?[a-z].*?) ([a-z]{2}) ", last)  # "Town ST and a note"
            if not m or m.group(2) not in STATE_CODES:
                return last, ""
        town, last = m.group(1), m.group(2)
    return town, leading_state(last) or STATE_NAMES.get(last, last)


STREET_WORDS = {"street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd", "drive": "dr", "lane": "ln",
                "court": "ct", "place": "pl", "parkway": "pkwy", "highway": "hwy", "suite": "ste", "north": "n",
                "south": "s", "east": "e", "west": "w"}


def address_key(address: str) -> str:
    """An address compared the way people write it: its street, town and state, with the postal code, the country
    and "Street" against "St" left aside."""
    town, state = place_of(address)
    parts = [p for p in (address or "").split(",") if p.strip()]
    first = norm(parts[0]) if len(parts) > 1 else ""
    street = " ".join(STREET_WORDS.get(w, w) for w in first.split())
    return f"{'' if street == town else street}|{town}|{state}"


def street_of(row: dict) -> str:
    """The street an address starts with (house number and street name), or '' when it starts with none."""
    first = (row.get("address") or "").split(",")[0]
    return " ".join(norm(first).split()[:2]) if re.match(r"^\s*\d", first) else ""


def business_key(row: dict) -> str:
    """One key per business: its website's domain; with no website, its name with its town and state (never the
    name alone: two businesses of one name in two towns are two businesses)."""
    site = site_key(row.get("website", ""))
    if site:
        return f"site:{site}"
    town, state = place_of(row.get("address", ""))
    name = name_key(row.get("name", ""))
    if town or state:
        return f"name:{name}|{town}|{state}"
    digits = re.sub(r"\D", "", row.get("phone") or "")[-10:]
    return f"name:{name}|phone:{digits}" if digits else f"name:{name}|"


def location_key(row: dict) -> str:
    """One key per location: the business key with the town and state (a name key carries them already)."""
    base = business_key(row)
    if base.startswith("name:"):
        return base
    town, state = place_of(row.get("address", ""))
    return f"{base}|{town}|{state}"


def lead_key(row: dict, per: str = "business", keys: int = 1) -> str:
    """One key per business (or per location), so duplicates merge. keys 1: how a 0.1.1 run folder keyed its
    leads, kept so its files read the same; keys 2: business_key and location_key."""
    if keys >= 2:
        return location_key(row) if per == "location" else business_key(row)
    site = site_key(row.get("website", ""))
    street = " ".join(norm(row.get("address", "")).split()[:2])
    base = f"site:{site}" if site else f"name:{name_key(row.get('name', ''))}"
    if per == "location" and street:
        return f"{base}|{street}"
    return base


def row_key(row: dict, per: str = "business", keys: int = 1) -> str:
    """The business a decision is about: in a check run, the earlier business it re-read; else its own key."""
    return row.get("check_key") or lead_key(row, per, keys)


def plan_key(plan: dict, row: dict) -> str:
    """A row's key the way its run folder keys rows."""
    return row_key(row, plan["one_row_per"], plan.get("keys", 1))


def config_id(name: str, data: bytes) -> str:
    """The config ID: the search name and the first 8 hex digits of the SHA-256 of the config file's bytes."""
    return f"{name} #{hashlib.sha256(data).hexdigest()[:8]}"


def run_config_file(run: Path):
    return next((run / f"config{s}" for s in (".toml", ".json") if (run / f"config{s}").is_file()), None)


def config_id_of(run: Path, plan: dict) -> str:
    """The run's config ID; a 0.1.1 run folder gets it from the config copy it kept."""
    if plan.get("config_id"):
        return plan["config_id"]
    copy = run_config_file(run)
    return config_id(plan.get("name") or run.name, copy.read_bytes()) if copy else ""


def run_id_of(run: Path, plan: dict) -> str:
    return plan.get("run_id") or run.name


TABLE_LINE = re.compile(r"^\s*\[\[?\s*([A-Za-z0-9_.-]+)\s*\]\]?\s*(#.*)?$")
SETTING_LINE = re.compile(r"^(\s*)([A-Za-z0-9_-]+)(\s*=\s*)(.*)$")


def split_comment(rest: str) -> tuple:
    """A TOML value and its trailing comment: ('value  ', '# comment'), ignoring a # inside a string."""
    quote, i = "", 0
    while i < len(rest):
        ch = rest[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return rest[:i], rest[i:]
        i += 1
    return rest, ""


def annotate_config(text: str) -> str:
    """The config with each listed setting's note at the start of its comment: `# one of: a | b`, `# a number | *`
    or `# a number`, then the explanation it had. Values never change; a note already there stays as it is."""
    out, table, open_quote = [], "", ""
    for line in text.splitlines():
        if open_quote:
            if open_quote in line:
                open_quote = ""
            out.append(line)
            continue
        header = TABLE_LINE.match(line)
        if header:
            table = header.group(1)
            out.append(line)
            continue
        m = SETTING_LINE.match(line)
        if m:
            value, comment = split_comment(m.group(4))
            for quote in ('"""', "'''"):
                if value.strip().startswith(quote) and value.count(quote) == 1:
                    open_quote = quote
            note = NOTES.get(f"{table}.{m.group(2)}" if table else m.group(2))
            body = comment[1:].strip()
            if note and not open_quote and not body.startswith(note):
                body = note + (f". {body}" if body else "")
                value = value if comment else value.rstrip() + "  "
                line = f"{m.group(1)}{m.group(2)}{m.group(3)}{value}# {body}"
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") or not text else "")


def complete_config(text: str) -> tuple:
    """A TOML config as the saved copies keep it: every setting the template has, the ones the config leaves out
    added with their template value (each the code's own default) and note, then each setting's option note.
    Returns the text and the dotted paths added. No value the config sets changes; when the config cannot be
    filled that safely, only the notes are written and the paths are empty."""
    try:
        template = config_fill.TEMPLATE.read_text(encoding="utf-8")
        added = config_fill.missing_settings(text, template)
        filled = config_fill.fill(text, template)
    except (OSError, ValueError):
        added, filled = [], text
    return annotate_config(filled), added


def same_values(a: str, a_suffix: str, b: str, b_suffix: str, where: str) -> bool:
    """Whether two configs set the same values, each TOML one filled first with the settings it leaves out."""
    filled = [complete_config(t)[0] if x == ".toml" else t for t, x in ((a, a_suffix), (b, b_suffix))]
    return parse_config(filled[0], a_suffix, where) == parse_config(filled[1], b_suffix, where)


def missing_notes(text: str) -> list:
    """The settings in a TOML config whose line lacks its note, as dotted paths."""
    before, after = text.splitlines(), annotate_config(text).splitlines()
    paths, table = [], ""
    for old, new in zip(before, after):
        header = TABLE_LINE.match(old)
        if header:
            table = header.group(1)
        elif old != new:
            key = SETTING_LINE.match(old).group(2)
            paths.append(f"{table}.{key}" if table else key)
    return paths


def entry_key(entry: str) -> str:
    """Key for a bare entry in a list: a URL or domain, else a name."""
    entry = (entry or "").strip()
    looks_like_site = "://" in entry or re.fullmatch(r"[\w.-]+\.[a-z]{2,}(/\S*)?", entry.lower())
    if looks_like_site and site_key(entry):
        return f"site:{site_key(entry)}"
    return f"name:{name_key(entry)}"


def read_lines_or_list(value, base: Path) -> list:
    """A config list, or a path to a file with one entry per line."""
    if isinstance(value, str) and value.strip():
        path = (base / os.path.expanduser(value)).resolve()
        if path.is_file():
            return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.lstrip().startswith("#")]
        return [value]
    return [str(v) for v in as_list(value)]


@contextlib.contextmanager
def locked(run: Path):
    """An exclusive lock on the run folder for one read-change-write."""
    with open(run / ".lock", "a+") as handle:
        if fcntl:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        else:  # pragma: no cover - Windows
            import msvcrt
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


@contextlib.contextmanager
def editing(run: Path):
    """Lock the run, hand over its state, and save it when the block ends cleanly."""
    with locked(run):
        state = read_json(run / "state.json")
        yield state
        write_json(run / "state.json", state)


def csv_line(values: list) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(values)
    return buffer.getvalue()


def read_rows(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def write_rows(path: Path, columns: list, rows: list) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run_folder(value: str) -> Path:
    run = Path(os.path.expanduser(value)).resolve()
    if not (run / "plan.json").is_file():
        fail(f"{run} is not a lead-finder run folder (no plan.json). Run init first.")
    return run


def load_plan(run: Path) -> dict:
    plan = read_json(run / "plan.json")
    if plan.get("confidence_scale") != "1-5":
        fail(f"{run} was made by an earlier lead-finder, before the 1 to 5 confidence key, and this version "
             "can't read it. Start a new run of its search; `discard` deletes this folder once the user says so.")
    return plan


def slice_of(plan: dict, slice_id: str) -> dict:
    return next((s for s in plan["slices"] if s["id"] == slice_id), {})


def agent_record(state: dict, agent_id: str) -> tuple:
    wanted = (agent_id or "").strip().lower()
    for key, record in state["agents"].items():
        if key.lower() == wanted:
            return key, record
    fail(f"no agent {agent_id!r} in this run; agents are {', '.join(state['agents'])}")


def home() -> Path:
    return Path(os.environ.get("LEAD_FINDER_HOME") or Path.home() / ".claude" / "lead-finder")


def log_action(run: Path, agent: str, kind: str, outcome: str, seconds, tool: str, note: str) -> None:
    with open(run / "actions.csv", "a", newline="", encoding="utf-8") as handle:
        handle.write(csv_line([now(), agent, kind, outcome, "" if seconds is None else seconds, tool,
                               one_line(note)[:300]]))


def new_agent(kind: str, slice_id: str, mode: str, budget: dict, status: str) -> dict:
    return {"kind": kind, "slice": slice_id, "mode": mode, "budget": dict(budget), "status": status,
            "launched": None, "started": None, "last": None, "finished": None,
            "searches": 0, "fetches": 0, "yes": 0, "no": 0, "note": "", "model": "", "effort": "",
            "tokens": None, "tool_uses": None, "duration_ms": None, "reads": {}, "claimed": None}


def step(record: dict):
    """Seconds since this agent's last logged step, and mark this one."""
    moment = now()
    seconds = seconds_between(record.get("last") or record.get("started") or record.get("launched"), moment)
    record["last"] = moment
    record["started"] = record.get("started") or moment
    return seconds


def activate(state: dict, agent_id: str, record: dict) -> None:
    """An agent that acts is working: take it off the queue and the held list."""
    if record["status"] in ("queued", "held", "launched"):
        state["queue"] = [i for i in state["queue"] if i != agent_id]
        state["held"] = [i for i in state["held"] if i != agent_id]
        record["status"] = "working"
        record["launched"] = record.get("launched") or now()


def ended_message(record: dict) -> str:
    if record["status"] == "replaced":
        return "another agent has taken over your work. Send your final reply now."
    return "you already ran done. Send your final reply now."


def stop_reason(plan: dict, state: dict) -> str:
    """Why the whole run is over, or ''."""
    if state.get("halted"):
        return "the run was stopped" + (f" ({state['halted']['reason']})" if state["halted"].get("reason") else "")
    totals = plan["run"]["totals"]
    target = int(totals.get("target") or 0)
    if target and len(state["yes_keys"]) >= target:
        return f"the run reached its target of {target} unique yes leads"
    for field in ("searches", "fetches"):
        cap = int(totals.get(field) or 0)
        if cap and sum(a[field] for a in state["agents"].values()) >= cap:
            return f"the run used all {cap} {field}"
    return ""


def release_claim(state: dict, agent_id: str, record: dict) -> None:
    """Put a page an agent claimed but never read back in the retry queue, and a business a check agent claimed
    back in the check queue when it read nothing for it (one it tried and left undecided stays undecided)."""
    if record.get("claimed"):
        for item in state["retries"]:
            if item["status"] == "claimed" and item["by"] == agent_id:
                item["status"], item["by"] = "waiting", ""
        record["claimed"] = None
    for item in state.get("checks", []):
        if item["status"] == "claimed" and item["by"] == agent_id:
            if record.get("check_reads"):
                item["status"] = "no decision"
            else:
                item["status"], item["by"] = "waiting", ""
    for item in state.get("expands", []):  # one it read for is followed as far as it got; one unread goes back
        if item["status"] == "claimed" and item["by"] == agent_id:
            if record.get("expand_reads") or item.get("followed"):
                item["status"] = "done"
            else:
                item["status"], item["by"] = "waiting", ""
    record["check_key"] = None
    record["expand_key"] = None


def check_budget(plan: dict) -> dict:
    """A check agent's budget: the slice budget's searches and reads, and no cap on yes decisions."""
    b = plan["run"]["budget"]
    return {"searches": b["searches"], "fetches": b["fetches"], "max_leads": None}


def expand_budget(plan: dict) -> dict:
    """An expand agent's budget: the slice budget's reads, its searches only when expand_search is on, and no cap
    on yes decisions (expand_cap limits each business instead)."""
    b = plan["run"]["budget"]
    return {"searches": b["searches"] if (plan.get("expand") or {}).get("search") else 0, "fetches": b["fetches"],
            "max_leads": None}


def expands_left(record: dict) -> int:
    """How many more businesses an expand agent is counted on to follow."""
    fetches = record["budget"]["fetches"]
    if fetches is None:
        return max(0, NOMINAL_EXPANDS - len(record.get("expanded", [])))
    return max(0, (int(fetches) - record["fetches"]) // READS_PER_EXPAND)


def check_reads_per(plan: dict) -> int:
    """Pages a check agent reads for each business: two, or a contacts rerun's contact_reads."""
    if (plan.get("check_run") or {}).get("contacts"):
        return max(1, int(plan["run"].get("contact_reads") or 1))
    return READS_PER_CHECK


def checks_left(record: dict, per: int = READS_PER_CHECK) -> int:
    """How many more businesses a check agent is counted on to check."""
    fetches = record["budget"]["fetches"]
    if fetches is None:
        return max(0, NOMINAL_CHECKS - record["yes"] - record["no"])
    return max(0, (int(fetches) - record["fetches"]) // per)


def quiet_minutes(record: dict):
    return minutes_since(record.get("last") or record.get("started") or record.get("launched"))


# ---------------------------------------------------------------- config

def load_config(path: Path) -> dict:
    if not path.is_file():
        fail(f"no config at {path}")
    return parse_config(path.read_text(encoding="utf-8"), path.suffix.lower(), str(path))


def parse_config(text: str, suffix: str, where: str) -> dict:
    if suffix == ".json":
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            fail(f"{where} is not valid JSON: {exc}")
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10 or earlier
        try:
            import tomli as tomllib  # type: ignore
        except ModuleNotFoundError:
            fail("a TOML config needs Python 3.11 or later; use one, or write the config as JSON")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        fail(f"{where} is not valid TOML: {exc}")


def check_config(cfg: dict) -> list:
    problems = []
    if not one_line(cfg.get("business", {}).get("offer")):
        problems.append("business.offer (what the business sells, and to whom)")
    if not one_line(cfg.get("criteria", {}).get("looking_for")):
        problems.append("criteria.looking_for (what a lead is, in one sentence)")
    criteria = cfg.get("criteria", {}) or {}
    if not (as_list(criteria.get("core_criteria")) or as_list(criteria.get("must_have"))):
        problems.append("criteria.core_criteria (at least one; an older must_have is read the same way)")
    for i, item in enumerate(as_list(criteria.get("nice_to_have")), 1):
        weight = item.get("weight", 1) if isinstance(item, dict) else 1
        if option_problem("criteria.nice_to_have.weight", weight):
            problems.append(f"criteria.nice_to_have {i}: weight must be 1 to 3 (raises a lead's rank) "
                            "or -1 to -3 (lowers it)")
    problems += check_size(cfg)
    based_on = cfg.get("based_on")
    if based_on is not None and not (isinstance(based_on, str) and one_line(based_on)):
        problems.append("based_on must be the name of the saved config this one was copied from")
    elif based_on and cfg.get("name") and slug(based_on) == slug(cfg["name"]):
        problems.append("based_on names this config itself; it must name the config this one was copied from")
    run = cfg.get("run", {}) or {}
    for key in ("split", "browser", "new_slices", "manager", "manager_model", "manager_effort", "join"):
        problems += option_problem(f"run.{key}", run.get(key, DEFAULT_RUN[key]))
    if "{query}" not in run.get("browser_search_url", DEFAULT_RUN["browser_search_url"]):
        problems.append("run.browser_search_url must contain {query}")
    model, effort = run.get("model", DEFAULT_RUN["model"]), run.get("effort", DEFAULT_RUN["effort"])
    problems += check_profile(model, effort, "run")
    problems += option_problem("run.browser_model", run.get("browser_model", ""))
    problems += option_problem("run.browser_effort", run.get("browser_effort", ""))
    for i, entry in enumerate(as_list(run.get("mix"))):
        if not isinstance(entry, dict):
            problems.append(f"run.mix entry {i + 1} must be a table with model, effort and share")
            continue
        problems += check_profile(entry.get("model"), entry.get("effort"), f"run.mix entry {i + 1}", "run.mix")
        share = entry.get("share", 1)
        if not isinstance(share, (int, float)) or share <= 0:
            problems.append(f"run.mix entry {i + 1} share must be a number above 0")
    for override in as_list(run.get("slices")):
        if not isinstance(override, dict):
            continue
        where = f"run.slices {override.get('slice', '?')}"
        if override.get("mode"):
            problems += option_problem("run.slices.mode", override["mode"], f"{where} mode")
        if override.get("model") or override.get("effort"):
            problems += check_profile(override.get("model") or model, override.get("effort") or effort, where,
                                      "run.slices")
    budget = run.get("budget") or {}
    reads = budget.get("contact_reads", 1)
    if isinstance(reads, bool) or not isinstance(reads, int) or reads < 0:
        problems.append(f"run.budget.contact_reads must be a whole number (0 turns the extra contact reads off), "
                        f"not {reads!r}")
    problems += check_collect(cfg)
    return problems


def collect_settings(cfg: dict) -> dict:
    """The [collect] table with every default filled in."""
    collect = {**DEFAULT_COLLECT, **(cfg.get("collect") or {})}
    collect["contact_words"] = [one_line(w) for w in as_list(collect["contact_words"]) if one_line(w)]
    collect["request_words"] = [one_line(w) for w in as_list(collect["request_words"]) if one_line(w)]
    return collect


def check_collect(cfg: dict) -> list:
    raw = cfg.get("collect") or {}
    if not isinstance(raw, dict):
        return ["collect must be a table: [collect]"]
    problems = []
    collect = {**DEFAULT_COLLECT, **raw}
    for key in ("one_row_per", "expand", "expand_search", "expand_scope", "expand_decision"):
        problems += option_problem(f"collect.{key}", collect[key])
    cap = collect["expand_cap"]
    if not (is_star(cap) or (isinstance(cap, int) and not isinstance(cap, bool) and cap >= 1)):
        problems.append(f'collect.expand_cap must be a whole number from 1, or "*" for no cap, not {cap!r}')
    for key in ("contact_words", "request_words"):
        if not all(isinstance(w, str) for w in as_list(collect[key])):
            problems.append(f"collect.{key} must be a list of words and phrases")
    if collect["expand"] == "on" and collect["one_row_per"] != "location":
        problems.append('collect.expand = "on" follows a yes business\'s other locations, one row each: it needs '
                        'collect.one_row_per = "location"')
    return problems


def size_of(cfg: dict) -> dict:
    size = (cfg.get("criteria") or {}).get("size")
    return size if isinstance(size, dict) else {}


def check_size(cfg: dict) -> list:
    """criteria.size: the staff-size rule, said once. Optional."""
    size = (cfg.get("criteria") or {}).get("size")
    if size is None:
        return []
    if not isinstance(size, dict):
        return ["criteria.size must be a table: [criteria.size] with min, max and counts"]
    problems = [f"criteria.size.{k} is not a size setting; use {', '.join(SIZE_KEYS)}" for k in size if k not in SIZE_KEYS]
    for key in ("min", "max", "prefer_min", "prefer_max"):
        value = size.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            problems.append(f"criteria.size.{key} must be a whole number")
    numbers = {k: size.get(k) for k in ("min", "max", "prefer_min", "prefer_max") if isinstance(size.get(k), int)}
    if not numbers:
        problems.append("criteria.size needs min, max or prefer_min")
    for low, high in (("min", "max"), ("prefer_min", "prefer_max")):
        if low in numbers and high in numbers and numbers[low] > numbers[high]:
            problems.append(f"criteria.size.{low} must not be above {high}")
    problems += option_problem("criteria.size.counts", size.get("counts", "organization"))
    problems += option_problem("criteria.size.prefer_weight", size.get("prefer_weight", 2))
    return problems


def size_line(size: dict) -> str:
    """The one sentence the agents read about size."""
    low, high = size.get("min"), size.get("max")
    if low and high:
        band = f"{low:,} to {high:,} staff"
    elif low:
        band = f"{low:,} or more staff"
    elif high:
        band = f"up to {high:,} staff"
    else:
        band = "Staff"
    where = ("counted across the whole organization, not just the office you read (a franchise location is "
             "its own organization)" if size.get("counts", "organization") == "organization" else
             "counted at the office or location you read, not the whole organization")
    parts = [f"{band}, {where}."]
    outside = ([f"fewer than {low:,}"] if low else []) + ([f"more than {high:,}"] if high else [])
    if outside:
        parts.append(" or ".join(outside).capitalize() + " is a no.")
    p_low, p_high = size.get("prefer_min"), size.get("prefer_max")
    if p_low or p_high:
        prefer = (f"{p_low:,} to {p_high:,}" if p_low and p_high else f"{p_low:,} or more" if p_low
                  else f"up to {p_high:,}")
        parts.append(f"{prefer} ranks higher (weight {size.get('prefer_weight', 2)}).")
    parts.append("When no page states a headcount, judge from what you read (offices, named staff, departments, "
                 "job openings) and say so in the reason. Record the number in `staff` and the phrase and page "
                 "it came from in `staff_evidence`.")
    return " ".join(parts)


def size_repeats(cfg: dict, extra: list) -> list:
    """Where the config says size again outside criteria.size."""
    if not size_of(cfg):
        return []
    business, criteria = cfg.get("business") or {}, cfg.get("criteria") or {}
    places = [("business.good_customer", business.get("good_customer")),
              ("criteria.looking_for", criteria.get("looking_for"))]
    for key in ("core_criteria", "must_have", "deal_breakers", "nice_to_have"):
        for i, item in enumerate(as_list(criteria.get(key)), 1):
            places.append((f"criteria.{key} {i}", item.get("signal") if isinstance(item, dict) else item))
    found = [f"{where} (\"{one_line(text)[:60]}\")" for where, text in places
             if isinstance(text, str) and SIZE_WORDS.search(text)]
    found += [f"collect.extra_columns ({c})" for c in extra
              if c not in SIZE_COLUMNS and re.search(r"employee|headcount|staff|size", c)]
    return found


def contact_repeats(extra: list) -> list:
    """Extra columns that repeat the standard contact_name and contact_title."""
    return [c for c in extra if c not in ("contact_name", "contact_title") and CONTACT_WORDS.search(c)]


def core_first(criteria: dict) -> dict:
    """The criteria with core_criteria (or an older must_have) merged under one key, right after looking_for."""
    rest = dict(criteria or {})
    core = as_list(rest.pop("core_criteria", None)) + as_list(rest.pop("must_have", None))
    return {"looking_for": rest.pop("looking_for", ""), "core_criteria": core, **rest}


def confidence_text() -> str:
    return ("how well your evidence supports the decision, whether it is yes or no. Use this key, and only "
            "these numbers:\n" + "\n".join(f"  - **{n} {name}:** {words}." for n, (name, words)
                                            in sorted(CONFIDENCE_KEY.items(), reverse=True)))


def run_settings(cfg: dict) -> dict:
    run = json.loads(json.dumps(DEFAULT_RUN))
    for key, value in (cfg.get("run", {}) or {}).items():
        if key in ("budget", "retry_budget", "totals", "backstop"):
            run[key] = {**DEFAULT_RUN[key], **(value or {})}
        else:
            run[key] = value
    run["contact_reads"] = int(run["budget"].pop("contact_reads", 1))  # per yes lead, not per agent
    run["retry_budget"].pop("contact_reads", None)
    for group in ("budget", "retry_budget"):
        run[group] = {k: count_or_star(v, f"run.{group}.{k}") for k, v in run[group].items()}
    run["totals"] = {k: count_or_star(v, f"run.totals.{k}") or 0 for k, v in run["totals"].items()}
    run["backstop"] = {k: count_or_star(v, f"run.backstop.{k}") or None for k, v in run["backstop"].items()}
    run["endless"] = is_star(run["agents"])
    run["agents"] = 0 if run["endless"] else count_or_star(run["agents"], "run.agents")
    run["slots_auto"] = is_star(run["slots"])
    run["slots"] = AUTO_SLOTS_START if run["slots_auto"] else count_or_star(run["slots"], "run.slots", low=1)
    run["browser_slots_auto"] = is_star(run["browser_slots"])
    if run["browser_slots_auto"]:
        run["browser_slots"] = min(BROWSER_CAP, run["slots"])
    else:
        run["browser_slots"] = count_or_star(run["browser_slots"], "run.browser_slots")
    run["browser_slots_set"] = None if run["browser_slots_auto"] else run["browser_slots"]
    run["browser_slots"] = min(run["browser_slots"], run["slots"])
    run["retry_min"] = max(1, int(run["retry_min"]))
    run["stuck_minutes"] = max(1, float(run["stuck_minutes"]))
    run["browser_model"] = run["browser_model"] or run["model"]
    run["browser_effort"] = run["browser_effort"] or run["effort"]
    run["mix"] = [{"model": e["model"], "effort": e["effort"], "share": float(e.get("share", 1))}
                  for e in as_list(run.get("mix"))]
    return run


# ---------------------------------------------------------------- packets

LABELS = {
    "offer": "What we offer",
    "serves": "Where and whom we can serve",
    "good_customer": "A good customer",
    "why_they_buy": "Why customers buy from us",
    "proof": "Proof we can point to",
    "price_point": "Price point or size",
    "looking_for": "Looking for",
    "core_criteria": "Core criteria (weigh each one, and say in the reason whether it was shown, inferred or "
                     "unchecked)",
    "nice_to_have": "Nice to have (a weight of 1 to 3 raises a lead's rank; -1 to -3 lowers it)",
    "deal_breakers": "Deal-breakers (a no when a page you read shows one; one you couldn't check is not a no "
                     "by itself)",
    "counter_examples": "Not a fit, though they may look like one (and why)",
    "example_leads": "Example good leads (what a yes looks like)",
    "keywords": "Keywords: the words these leads use about themselves",
    "angles": "Search angles",
    "fit_signals": "Fit signals: phrases on a page that show a must-have",
    "red_flags": "Red flags: phrases that point to no",
    "negative_keywords": "Noise words: results with these are usually wrong",
    "places": "Places",
    "seed_sources": "Seed sources: list pages to start from",
    "blocked_domains": "Blocked domains: pass these to WebSearch as blocked_domains, and never fetch them",
    "allowed_domains": "Allowed domains",
}


def render_value(value) -> list:
    lines = []
    for item in as_list(value):
        if isinstance(item, dict):
            text = item.get("signal") or item.get("text") or item.get("name") or json.dumps(item)
            weight = item.get("weight")
            lines.append(f"  - {one_line(text)}" + (f" (weight {weight})" if weight is not None else ""))
        else:
            lines.append(f"  - {one_line(item)}")
    return lines


def render_section(data: dict, skip=()) -> list:
    lines = []
    for key, value in (data or {}).items():
        if key in skip or value in (None, "", [], {}):
            continue
        label = LABELS.get(key, key.replace("_", " ").capitalize())
        if isinstance(value, (list, dict)):
            lines.append(f"- **{label}:**")
            lines.extend(render_value(value if isinstance(value, list) else [value]))
        else:
            lines.append(f"- **{label}:** {one_line(value)}")
    return lines


def business_packet(cfg: dict, customers: list) -> str:
    lines = [
        "# My business",
        "",
        "The business doing the searching. Use it to judge whether a lead could really buy",
        "from it: what the lead needs, its size, and whether it sits where this business can",
        "serve. Keep everything in this section out of search queries.",
        "",
    ]
    lines += render_section(cfg.get("business", {}), skip=("current_customers",))
    if customers:
        lines += [f"- **Current customers:** {len(customers)}. `seen` lists them as `customer`; skip them."]
    return "\n".join(lines) + "\n"


REQUEST_KINDS = ("a page or form where the lead invites offers from outside businesses like My business: a new "
                 "vendor, supplier or product submission form for a business that sells goods, a booking inquiry "
                 "for a performer, a request for proposals, bids or vendor registration for a service. A form for "
                 "the lead's own customers is not one (ordering, a wholesale account for buyers, a quote for the "
                 "lead's own work, a job application): note it in other contacts instead")


def criteria_packet(cfg: dict, extra: list, per: str, collect: dict = None) -> str:
    collect = collect or collect_settings(cfg)
    lines = ["# What we are looking for", ""]
    lines += render_section(cfg.get("criteria", {}), skip=("size",))
    if size_of(cfg):
        lines.append(f"- **Size:** {size_line(size_of(cfg))}")
    lines += ["", "## Search", ""]
    lines += render_section(cfg.get("search", {})) or ["- No search hints. Use the words a lead would use about itself."]
    lines += ["", "## Collect", "",
              ("- One row per location: each location of a business is its own row, with its own address."
               if per == "location" else "- One row per business."),
              "- Columns: " + ", ".join(LEAD_COLUMNS + extra) + ", decision, confidence, reason, sources.",
              "- **Contact links:** menu and footer links named " + ", ".join(f'"{w}"' for w in collect["contact_words"])
              + ". They lead to the contact page, a contact form and the locations page."]
    if collect["request_words"]:
        lines.append("- **Request links:** links named " + ", ".join(f'"{w}"' for w in collect["request_words"])
                     + f". They lead to the request form: {REQUEST_KINDS}.")
    else:
        lines.append(f"- **Request form:** {REQUEST_KINDS}.")
    if extra:
        lines.append("- Record the extra columns with `--set column=value`.")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- plan

def slice_ids(count: int) -> list:
    width = max(2, len(str(count)))
    return [f"A{i:0{width}d}" for i in range(1, count + 1)]


def new_slice(slice_id: str, run: dict, places: list, angles: list, seeds: list) -> dict:
    return {
        "id": slice_id,
        "mode": "browser" if run["browser"] == "on" else "web",
        "mode_set": False,
        "places": places,
        "angles": angles,
        "seeds": seeds,
        "budget": dict(run["budget"]),
        "model": run["model"],
        "effort": run["effort"],
        "profile_set": False,
    }


def cut_cells(places: list, angles: list, split: str) -> list:
    """The place-and-angle cells a split makes; slices take them in turn."""
    if split == "same" or (not places and not angles):
        return [(places, angles)]
    if split == "by_place" or (split == "grid" and not angles):
        return [([p], angles) for p in places] or [(places, angles)]
    if split == "by_angle" or (split == "grid" and not places):
        return [(places, [a]) for a in angles] or [(places, angles)]
    return [([p], [a]) for p in places for a in angles]


def assign_profiles(slices: list, run: dict, counts: list) -> None:
    """Give each slice in turn its model and effort: its own override, else the mix by share, else the run's.

    counts holds how many slices each mix entry has had so far, so slices added later continue the
    same shares."""
    mix = run.get("mix") or []
    while len(counts) < len(mix):
        counts.append(0)
    for s in slices:
        if s.get("profile_set") or not mix:
            continue
        pick = min(range(len(mix)), key=lambda i: (counts[i] / mix[i]["share"], i))
        counts[pick] += 1
        s["model"], s["effort"], s["profile_set"] = mix[pick]["model"], mix[pick]["effort"], True


def build_slices(cfg: dict, run: dict) -> list:
    """Cut the search into slices: places by angles, with the seed pages shared out."""
    search = cfg.get("search", {})
    places = [one_line(p) for p in as_list(search.get("places")) if one_line(p)]
    angles = [one_line(a) for a in as_list(search.get("angles") or search.get("keywords")) if one_line(a)]
    seeds = [one_line(s) for s in as_list(search.get("seed_sources")) if one_line(s)]
    cells = cut_cells(places, angles, run["split"])
    count = run["agents"] or len(cells)

    slices = []
    for index, slice_id in enumerate(slice_ids(count)):
        mine = cells[index::count] if len(cells) > count else [cells[index % len(cells)]]
        slice_places, slice_angles = [], []
        for cell_places, cell_angles in mine:
            slice_places += [p for p in cell_places if p not in slice_places]
            slice_angles += [a for a in cell_angles if a not in slice_angles]
        slices.append(new_slice(slice_id, run, slice_places, slice_angles, seeds[index::count]))
    return apply_overrides(slices, run)


def apply_overrides(slices: list, run: dict) -> list:
    """Apply the config's [[run.slices]] blocks, then note which slices overlap."""
    by_id = {s["id"]: s for s in slices}
    for override in as_list(run.get("slices")):
        named = str(override.get("slice") or override.get("agent") or "").upper()
        target = by_id.get(named)
        if not target:
            fail(f"run.slices names slice {named!r}, which is not one of {', '.join(by_id)}")
        for field in ("places", "angles", "seeds"):
            if field in override:
                target[field] = [one_line(v) for v in as_list(override[field])]
        if override.get("mode"):
            if override["mode"] not in MODES:
                fail(f"run.slices mode must be web or browser, not {override['mode']!r}")
            target["mode"], target["mode_set"] = override["mode"], True
        if override.get("model") or override.get("effort"):
            target["model"] = override.get("model") or run["model"]
            target["effort"] = override.get("effort") or run["effort"]
            target["profile_set"] = True
        target["budget"].update({k: count_or_star(v, f"run.slices {named} budget.{k}")
                                 for k, v in (override.get("budget", {}) or {}).items()})

    note_overlaps(slices)
    return slices


def note_overlaps(slices: list) -> None:
    shared = {}
    for s in slices:
        shared.setdefault((tuple(s["places"]), tuple(s["angles"])), []).append(s["id"])
    for s in slices:
        s["shares_slice_with"] = [i for i in shared[(tuple(s["places"]), tuple(s["angles"]))] if i != s["id"]]


def spread_order(slices: list) -> list:
    """Order slices so the first ones cover as many places and angles as they can."""
    left, order = list(slices), []
    while left:
        used_places, used_angles, picked = set(), set(), []
        for s in left:
            if set(s["places"]) & used_places or set(s["angles"]) & used_angles:
                continue
            picked.append(s)
            used_places |= set(s["places"])
            used_angles |= set(s["angles"])
        picked = picked or [left[0]]
        order += picked
        left = [s for s in left if s not in picked]
    return [s["id"] for s in order]


def slice_profile(s: dict, plan: dict) -> str:
    """The model and effort a slice's agent runs on."""
    r = plan["run"]
    if s.get("mode") == "browser" and not s.get("profile_set"):
        return profile_name(r["browser_model"], r["browser_effort"])
    return profile_name(s.get("model") or r["model"], s.get("effort") or r["effort"])


def spend_line(plan: dict) -> str:
    """The most the run can spend, or why it has no ceiling."""
    r = plan["run"]
    totals = r["totals"]
    parts = []
    for field in ("searches", "fetches"):
        caps = [s["budget"][field] for s in plan["slices"]]
        if totals.get(field):
            parts.append(f"{totals[field]} {field}")
        elif None in caps:
            parts.append(f"no ceiling on {field} (an agent decides when its slice is used up)")
        else:
            parts.append(f"{sum(caps)} {field}")
    line = "Most the slices can spend: " + ", ".join(parts) + (f". Target: {totals['target']} unique yes leads." if totals['target'] else ". No target: the slices run their budgets.")
    if r.get("endless"):
        line += " agents = \"*\": the run adds new slices as these run out, until the user says stop."
    return line


def check_table(plan: dict, state: dict = None) -> str:
    """What a check rerun will do: how many earlier businesses, how many agents, what happens to unread sites."""
    c, r = plan["check_run"], plan["run"]
    budget = check_budget(plan)
    per = max(1, checks_left(new_agent("check", "", "web", budget, ""), check_reads_per(plan)))
    browser = state["browser"] if state else r["browser"]
    slots = state["slots"] if state else r["slots"]
    which = filter_text(c["decision"], c["levels"]) if (c["decision"] or c["levels"]) else "yes or no, every level"
    if c.get("contacts"):
        first = (f"Contacts rerun of `{plan['name']}`: {c['businesses']} earlier yes leads still missing a contact "
                 f"page or a request form, from {len(c['from'])} earlier run(s). Each gets {check_reads_per(plan)} "
                 "read(s) of its own site for its contact page, contact form, request form and contacts; its "
                 "decision stays as it was.")
    else:
        first = (f"Check rerun of `{plan['name']}`: {c['businesses']} earlier businesses ({which}) from "
                 f"{len(c['from'])} earlier run(s), each read again and decided again under this config.")
    rows = [first,
            f"Check agents (`{r['model']}` at `{r['effort']}`): {limit_text(budget['fetches'])} reads each: about "
            f"{per} businesses each, so about {math.ceil(c['businesses'] / per)} "
            f"agent{'s' if math.ceil(c['businesses'] / per) != 1 else ''}, {slots} at once.",
            ("A site the web tools can't read goes to a browser agent (`" + r["browser_model"] + "` at `"
             + r["browser_effort"] + "`); one the browser can't read either keeps its earlier decision, marked "
             "unchecked." if browser != "off" else
             "Browser: off. A site the web tools can't read keeps its earlier decision, marked unchecked."),
            "Finalize writes `changes.csv`: each business's decision before and after, and its new details."]
    if state:
        checks = state.get("checks", [])
        rows.append(f"Now: {sum(1 for x in checks if x['status'] == 'done')} decided again, "
                    f"{sum(1 for x in checks if x['status'] == 'claimed')} being checked, "
                    f"{sum(1 for x in checks if x['status'] == 'waiting')} waiting, "
                    f"{sum(1 for x in checks if x['status'] == 'no decision')} left undecided.")
    backstop = r.get("backstop") or {}
    pauses = []
    if backstop.get("check_in_minutes"):
        pauses.append(f"every {backstop['check_in_minutes']} minutes")
    if backstop.get("tokens"):
        pauses.append(f"after each {backstop['tokens']:,} agent tokens")
    if pauses:
        rows.append("Check-ins: the run pauses and asks whether to keep going " + " and ".join(pauses) + ".")
    return "\n".join(rows)


def plan_table(plan: dict, state: dict = None) -> str:
    if plan.get("check_run"):
        return check_table(plan, state)
    header = "| Slice | Mode | Model | Places | Angles | Seed pages | Searches | Fetches | Max yes |"
    rule = "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    if state:
        header, rule = header + " Status |", rule + " --- |"
    rows = [header, rule]
    for s in plan["slices"]:
        b = s["budget"]
        line = "| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            s["id"], s["mode"], slice_profile(s, plan), cell("; ".join(s["places"]) or "any"),
            cell("; ".join(s["angles"]) or "any"), len(s["seeds"]), limit_text(b["searches"]),
            limit_text(b["fetches"]), limit_text(b["max_leads"]))
        if state:
            line += f" {slice_status(state, s['id'])} |"
        rows.append(line)
    r = plan["run"]
    browser = state["browser"] if state else r["browser"]
    slots = state["slots"] if state else r["slots"]
    browser_slots = state["browser_slots"] if state else r["browser_slots"]
    slots_auto = state.get("slots_auto") if state else r.get("slots_auto")
    browser_auto = state.get("browser_slots_auto") if state else r.get("browser_slots_auto")
    profiles = sorted({slice_profile(s, plan) for s in plan["slices"]})
    slot_text = (f"slots \"*\": starts at {slots} agents at once, grows by {AUTO_SLOTS_STEP} up to {SLOT_CAP}, "
                 "and backs off when a limit every agent shares refuses steps" if slots_auto
                 else f"{slots} agents at once")
    browser_text = (f"browser agents scale with the pages waiting, up to {BROWSER_CAP}" if browser_auto
                    else f"up to {browser_slots} of them in the browser")
    rows += ["",
             f"{len(plan['slices'])} slices on {', '.join(f'`{p}`' for p in profiles)}, {slot_text} "
             f"({browser_text}). Browser: {browser}.",
             spend_line(plan)]
    if browser != "off":
        rb = r["retry_budget"]
        rows.append(f"Browser retry agents (`{r['browser_model']}` at `{r['browser_effort']}`) re-read refused pages, "
                    f"{limit_text(rb['fetches'])} reads each, launched as pages wait.")
    backstop = r.get("backstop") or {}
    checks = []
    if backstop.get("check_in_minutes"):
        checks.append(f"every {backstop['check_in_minutes']} minutes")
    if backstop.get("tokens"):
        checks.append(f"after each {backstop['tokens']:,} agent tokens")
    if checks:
        rows.append("Check-ins: the run pauses and asks whether to keep going " + " and ".join(checks) + ".")
    shared = [s["id"] for s in plan["slices"] if s["shares_slice_with"]]
    if shared:
        rows.append(f"Slices that overlap (expect duplicates): {', '.join(shared)}.")
    return "\n".join(rows)


def slice_status(state: dict, slice_id: str) -> str:
    """Where a slice stands, from the agents that worked it."""
    records = [(k, a) for k, a in state["agents"].items() if a["kind"] == "slice" and a["slice"] == slice_id]
    if not records:
        return "-"
    key, last = records[-1]
    label = last["status"]
    return label if len(records) == 1 else f"{label} ({key})"


# ---------------------------------------------------------------- metrics

def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def pct(part: int, whole: int):
    return round(100 * part / whole) if whole else 0


def minutes_of(a: dict) -> float:
    """One agent's working minutes: from its notice when recorded, else from its logged steps."""
    if a.get("duration_ms"):
        return a["duration_ms"] / 60000
    if a.get("started") and (a.get("finished") or a.get("last")):
        return (seconds_between(a["started"], a.get("finished") or a["last"]) or 0) / 60
    return 0.0


def agent_profile(a: dict, plan: dict) -> str:
    r = plan["run"]
    if a.get("model"):
        return profile_name(a["model"], a["effort"])
    if a["kind"] == "retry" or a["mode"] == "browser":
        return profile_name(r["browser_model"], r["browser_effort"])
    return profile_name(r["model"], r["effort"])


def profile_metrics(plan: dict, state: dict) -> dict:
    """Results by model and effort, over the agents that have started."""
    out = {}
    right = (state.get("score") or {}).get("by_profile") or {}
    for a in state["agents"].values():
        if not (a.get("started") or a.get("launched")):
            continue
        p = out.setdefault(agent_profile(a, plan), {"agents": 0, "decisions": 0, "yes": 0, "tokens": 0,
                                                    "tokens_from": 0, "agent_minutes": 0.0})
        p["agents"] += 1
        p["decisions"] += a["yes"] + a["no"]
        p["yes"] += a["yes"]
        p["agent_minutes"] += minutes_of(a)
        if a.get("tokens"):
            p["tokens"] += a["tokens"]
            p["tokens_from"] += 1
    for name, p in out.items():
        p["agent_minutes"] = round(p["agent_minutes"], 1)
        p["yes_rate"] = pct(p["yes"], p["decisions"])
        p["tokens_per_yes"] = round(p["tokens"] / p["yes"]) if p["tokens_from"] == p["agents"] and p["yes"] else None
        p["agent_minutes_per_yes"] = round(p["agent_minutes"] / p["yes"], 2) if p["yes"] else None
        p["yes_right_share"] = right.get(name)
    return out


def yields(plan: dict, state: dict) -> dict:
    """Yes and no decisions by place and by angle, from the slices that cover each."""
    slices = {s["id"]: s for s in plan["slices"]}
    out = {"places": {}, "angles": {}}
    for a in state["agents"].values():
        s = slices.get(a.get("slice"))
        if a["kind"] != "slice" or not s or not (a["yes"] or a["no"]):
            continue
        for group, names in (("places", s["places"]), ("angles", s["angles"])):
            for name in names:
                y = out[group].setdefault(name, {"yes": 0, "decisions": 0})
                y["yes"] += a["yes"]
                y["decisions"] += a["yes"] + a["no"]
    return out


def place_counts(plan: dict, groups: dict) -> tuple:
    """The businesses and the locations some final groups name, as two sets of keys. With location rows (keys 2)
    each group is one location, as finalize writes it. Otherwise a row with no town or state counts as a location of
    its own only when its business has no row that names one."""
    if plan.get("keys", 1) >= 2 and plan["one_row_per"] == "location":
        return {keyed_business(k, g[0])[0] for k, g in groups.items()}, set(groups)
    by_business = {}
    for k, g in groups.items():
        for r in g:
            business, location = keyed_business(k, r)
            by_business.setdefault(business, set()).add(location)
    locations = set()
    for keys in by_business.values():
        placed = {k for k in keys if not k.endswith("||")}
        locations |= placed or keys
    return set(by_business), locations


def names_agree(a: str, b: str) -> bool:
    """Two name keys that name one business: the same, one inside the other, or most of their words shared."""
    if not a or not b or a == b or a in b or b in a:
        return True
    wa, wb = set(a.split()), set(b.split())
    return len(wa & wb) / len(wa | wb) > 0.5


def deep_link(url: str) -> bool:
    """A website given as a page under a site (example.org/listing/acme) rather than the site itself."""
    path = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (url or "").strip().lower()).partition("/")[2]
    return bool(re.sub(r"(index\.html?|home)?/?(\?.*)?$", "", path))


def brand_agrees(a: str, b: str, host: str, towns: set) -> bool:
    """Two names on one site that start with the site's own brand (acme.example: 'Acme Dental (Springfield)' and
    'Acme Dental (Shelbyville)') name one business: the same first word, not the rows' town, its first four letters in
    the domain. A directory's businesses start with different words, or with the town the directory covers."""
    first_a, first_b = (a.split() or [""])[0], (b.split() or [""])[0]
    if first_a != first_b or len(first_a) < 3 or first_a in towns:
        return False
    return first_a[:4] in re.sub(r"[^a-z0-9]", "", host)


SPLIT_MARK = "|~"  # in a final group's key: a business split off a site that is not its own


def keyed_business(key: str, row: dict) -> tuple:
    """(business key, location key) of a row in the final group `key`. A business split off a site that is not its
    own (its group key carries SPLIT_MARK) is keyed by its name, town and state, as a business with no website is."""
    if SPLIT_MARK in key:
        row = {**row, "website": ""}
    return business_key(row), location_key(row)


def split_shared_sites(groups: dict) -> dict:
    """A site key whose rows name different businesses, given as pages under the site, is a directory, a platform
    the platform list doesn't know, or a business's site that lists others (a mall's store directory): its businesses
    split apart by name, so a shared site never merges them. Rows whose names start with the site's own brand stay
    together (a chain's store pages on its own site). The site stays the key of the business whose rows link its home
    page or carry its brand; the others, and every business on a site no one owns, are keyed by name (SPLIT_MARK)."""
    out = {}
    for key, group in groups.items():
        names = {name_key(r.get("name", "")) for r in group}
        if not key.startswith("site:") or len(names) < 2 or not any(deep_link(r.get("website", "")) for r in group):
            out[key] = group
            continue
        host = key[len("site:"):].split("|", 1)[0]
        towns = {w for r in group for w in place_of(r.get("address", ""))[0].split()[:1]}
        clusters = []
        for r in group:
            name = name_key(r.get("name", ""))
            home_cluster = next((c for c in clusters if names_agree(c[0], name)
                                 or brand_agrees(c[0], name, host, towns)), None)
            if home_cluster:
                home_cluster[1].append(r)
            else:
                clusters.append((name, [r]))
        if len(clusters) == 1:
            out[key] = group
            continue
        owner = next((c for c in clusters if any(not deep_link(r.get("website", "")) for r in c[1])
                      or brand_agrees(c[0], c[0], host, towns)), None)
        for cluster in clusters:
            out[key if cluster is owner else f"{key}{SPLIT_MARK}{cluster[0]}"] = cluster[1]
    return out


def listing_key(key: str) -> bool:
    """A site key naming a page on a shared platform or directory (facebook.com/acme), not the business's own site."""
    return key.startswith("site:") and "/" in key.split("|", 1)[0]


def join_nameless(groups: dict) -> dict:
    """A business recorded under its own website and also under a platform or directory page, or with no website, is
    one business: a group keyed by a platform page or by name joins the one own-site group with the same name in the
    same town and state. A name-keyed group with no such site then joins the one platform-page group that matches. When
    none or more than one matches, the group stays as it is."""
    def where(r):
        return (name_key(r.get("name", "")), *place_of(r.get("address", "")))

    def targets(keys):
        found = {}
        for key in keys:
            for r in out[key]:
                found.setdefault(where(r), set()).add(key)
        return found

    def join(movers, found):
        for key in movers:
            hits = set().union(*(found.get(where(r), set()) for r in out[key] if any(where(r)[1:])))
            if len(hits) == 1:
                target = hits.pop()
                out[target] = out[target] + out.pop(key)

    out = dict(groups)
    join([k for k in out if listing_key(k) or k.startswith("name:")],
         targets([k for k in out if k.startswith("site:") and not listing_key(k)]))
    join([k for k in out if k.startswith("name:")], targets([k for k in out if listing_key(k)]))
    return out


def final_groups(plan: dict, rows: list) -> dict:
    """Rows grouped the way finalize merges them: by the run's key. A site shared by different businesses splits by
    name, and a row from a platform or directory page, or with no website, joins its business's own site (same name,
    town and state). With location
    rows (keys 2), a row with no town or state joins its business's one located row, and rows of one business and
    town split by street only when they name two different streets."""
    groups = {}
    for r in rows:
        groups.setdefault(plan_key(plan, r), []).append(r)
    groups = join_nameless(split_shared_sites(groups))
    if plan.get("keys", 1) < 2 or plan["one_row_per"] != "location":
        return groups
    by_business = {}
    for key in groups:
        if key.startswith("site:") and key.count("|") == 2:
            by_business.setdefault(key.split("|", 1)[0], []).append(key)
    for business, keys in by_business.items():
        blank = f"{business}||"
        placed = [k for k in keys if k != blank]
        if blank in groups and len(placed) == 1:
            groups[placed[0]] = groups[placed[0]] + groups.pop(blank)
    out = {}
    for key, group in groups.items():
        streets = []
        for r in group:
            street = street_of(r)
            if street and street not in streets:
                streets.append(street)
        if len(streets) < 2:
            out[key] = group
            continue
        for r in group:
            out.setdefault(f"{key}|{street_of(r) or streets[0]}", []).append(r)
    return out


SAME_AS = "_same_as"  # in resolutions.json: keys `resolve --same-as` joined, each to the key it joins
BY_MERGE = "_by_merge"  # in resolutions.json: {key: [fields]} that `merge` wrote; every other entry is the user's


def settled_by_user(resolutions: dict, key: str) -> set:
    """The fields of a business the user settled with `resolve`: every entry `merge` did not mark as its own. A file
    from before 0.1.7 marks none, so all its entries count as the user's: a later merge then asks about a value that
    may have been its own, and never writes over one that may be the user's."""
    return set(resolutions.get(key) or {}) - set((resolutions.get(BY_MERGE) or {}).get(key) or [])


def settle(resolutions: dict, key: str, field: str, value: str, by_merge: bool = False) -> None:
    """Write one resolve entry, as the user's or as `merge`'s. Only `merge` settles a confidence and a reason, for the
    decision it writes, so they go when the user settles that decision the other way."""
    entry = resolutions.setdefault(key, {})
    if field == "decision" and not by_merge and entry.get("decision") != value:
        entry.pop("confidence", None)
        entry.pop("reason", None)
    entry[field] = value
    marks = resolutions.setdefault(BY_MERGE, {})
    own = {f for f in marks.pop(key, []) if f in entry and f != field} | ({field} if by_merge else set())
    if own:
        marks[key] = sorted(own)
    if not marks:
        del resolutions[BY_MERGE]


def entries_from(resolutions: dict, by_merge: bool) -> dict:
    """The resolve entries of a run that `merge` wrote, or those the user settled: {key: {field: value}}."""
    return {key: {f: v for f, v in entry.items() if (f not in settled_by_user(resolutions, key)) == by_merge}
            for key, entry in resolutions.items() if key not in (SAME_AS, BY_MERGE)}


def same_as_chain(joined: dict, key: str) -> list:
    """The keys a key joins, in order: A joined to B, B to C gives [B, C]."""
    chain, seen = [], {key}
    while joined.get(key) and joined[key] not in seen:
        key = joined[key]
        seen.add(key)
        chain.append(key)
    return chain


def join_same_as(groups: dict, joined: dict) -> dict:
    """Groups whose keys `resolve --same-as` joined: a group's rows go to the last group along its chain that has rows,
    whose key is kept. Both then merge field by field as any duplicate rows do."""
    out = dict(groups)
    for key in list(groups):
        target = next((k for k in reversed(same_as_chain(joined or {}, key)) if k in out), None)
        if target and key in out:
            out[target] = out[target] + out.pop(key)
    return out


def run_groups(run: Path, plan: dict, rows: list) -> dict:
    """final_groups, with the keys the user joined with `resolve --same-as` grouped as one business."""
    path = run / "resolutions.json"
    joined = (read_json(path).get(SAME_AS) or {}) if path.exists() else {}
    return join_same_as(final_groups(plan, rows), joined)


def compute_metrics(run: Path) -> dict:
    """Every running total, from the state, the decisions and the log."""
    plan = load_plan(run)
    state = read_json(run / "state.json")
    actions = read_rows(run / "actions.csv")
    rows = read_rows(run / "leads.csv")
    agents = state["agents"]
    yes_keys = set(state["yes_keys"])

    groups = run_groups(run, plan, rows)  # the rows finalize writes
    yes_by_key = {k: g for k, g in groups.items() if any(plan_key(plan, r) in yes_keys for r in g)}
    yes_groups = list(yes_by_key.values())
    all_businesses, all_locations = place_counts(plan, groups)
    yes_businesses, yes_locations = place_counts(plan, yes_by_key)
    checks = state.get("checks", [])
    expands = state.get("expands", [])

    def has(group, column):
        return any(r.get(column) for r in group)

    by_kind = {}
    for kind in ("search", "fetch"):
        steps = [a for a in actions if a["kind"] == kind]
        seconds = [float(a["seconds"]) for a in steps if a["seconds"]]
        outcomes = {o: sum(1 for a in steps if a["outcome"] == o) for o in OUTCOMES}
        by_kind[kind] = {"count": len(steps), "outcomes": outcomes,
                         "avg_seconds": round(sum(seconds) / len(seconds), 1) if seconds else None}
    fetch_tools = {}
    for a in actions:
        if a["kind"] == "fetch":
            tally = fetch_tools.setdefault(a.get("tool") or "unknown", {o: 0 for o in OUTCOMES})
            tally[a["outcome"]] = tally.get(a["outcome"], 0) + 1
    refused_domains = {}
    for a in actions:
        if a["kind"] == "fetch" and a["outcome"] in REFUSED:
            domain = domain_of(first_url(a["note"])) or "unknown"
            refused_domains[domain] = refused_domains.get(domain, 0) + 1
    by_method = {}
    for r in rows:
        m = by_method.setdefault(r.get("method") or "web", {"decisions": 0, "yes": 0})
        m["decisions"] += 1
        m["yes"] += r["decision"] == "yes"

    times = [t for t in (parse_time(a["time"]) for a in actions) if t]
    started = [parse_time(a.get("launched") or a.get("started")) for a in agents.values()
               if a.get("launched") or a.get("started")]
    first = min(started + times) if (started or times) else None
    last = max(times) if times else None
    wall_minutes = round((last - first).total_seconds() / 60, 1) if first and last else 0
    agent_minutes = sum(minutes_of(a) for a in agents.values())
    tokens = [a["tokens"] for a in agents.values() if a.get("tokens")]
    by_profile = profile_metrics(plan, state)
    yes = len(yes_keys)
    score = state.get("score") or {}
    precision = score.get("yes_right_share")
    statuses = {s: sum(1 for a in agents.values() if a["status"] == s)
                for s in ("held", "queued", "launched", "working", "done", "replaced")}
    active = [a for a in agents.values() if a["status"] in ACTIVE]
    retries = state["retries"]

    return {
        "run": plan["name"],
        "run_id": run_id_of(run, plan),
        "config_id": config_id_of(run, plan),
        "halted": bool(state.get("halted")),
        "agents": {
            "slices": len(plan["slices"]),
            "slots": state["slots"],
            "browser_slots": state["browser_slots"],
            "browser": state["browser"],
            "working": len(active),
            "working_in_browser": sum(1 for a in active if a["mode"] == "browser"),
            **statuses,
            "retry_agents": sum(1 for a in agents.values() if a["kind"] == "retry"),
        },
        "searches": by_kind["search"],
        "fetches": by_kind["fetch"],
        "fetch_tools": fetch_tools,
        "refused_domains": sorted(refused_domains.items(), key=lambda kv: -kv[1])[:8],
        "retries": {
            "queued": len(retries),
            "waiting": sum(1 for i in retries if i["status"] == "waiting"),
            "claimed": sum(1 for i in retries if i["status"] == "claimed"),
            "reread": sum(1 for i in retries if i["status"] == "done"),
            "readable_in_browser": sum(1 for i in retries if i["status"] == "done" and i["result"] == "ok"),
        },
        "decisions": {
            "recorded": len(rows),
            "businesses": len(all_businesses),
            "locations": len(all_locations),
            "duplicates": len(rows) - len(groups),
            "yes": yes,
            "no": sum(1 for k in groups if k not in yes_by_key),
            "yes_businesses": len(yes_businesses),
            "yes_locations": len(yes_locations),
            "no_businesses": len(all_businesses - yes_businesses),
            "no_locations": len(all_locations - yes_locations),
            "rows_per": plan["one_row_per"],
            "target": int(plan["run"]["totals"].get("target") or 0),
            "earlier_runs_loaded": len(state.get("prior", {})),
        },
        "expands": {
            "businesses": len(expands),
            "waiting": sum(1 for e in expands if e["status"] == "waiting"),
            "being_followed": sum(1 for e in expands if e["status"] == "claimed"),
            "followed": sum(1 for e in expands if e["status"] == "done"),
            "locations_followed": sum(e.get("followed", 0) for e in expands),
            "expand_agents": sum(1 for a in agents.values() if a["kind"] == "expand"),
            "decision": (plan.get("expand") or {}).get("decision", ""),
        } if (plan.get("expand") or {}).get("on") else {},
        "checks": {
            "businesses": len(checks),
            "waiting": sum(1 for c in checks if c["status"] == "waiting"),
            "being_checked": sum(1 for c in checks if c["status"] == "claimed"),
            "decided": sum(1 for c in checks if c["status"] == "done"),
            "no_decision": sum(1 for c in checks if c["status"] == "no decision"),
            "check_agents": sum(1 for a in agents.values() if a["kind"] == "check"),
        } if plan.get("check_run") else {},
        "by_method": by_method,
        "by_profile": by_profile,
        "yields": yields(plan, state),
        "contacts_on_yes": {c: sum(1 for g in yes_groups if has(g, c))
                            for c in ("email", "phone", "website", "address", "contact_page", "contact_form",
                                      "request_form")},
        "time": {
            "wall_minutes": wall_minutes,
            "agent_minutes": round(agent_minutes, 1),
            "wall_minutes_per_yes": round(wall_minutes / yes, 2) if yes else None,
            "agent_minutes_per_yes": round(agent_minutes / yes, 2) if yes else None,
        },
        "tokens": {
            "reported_agents": len(tokens),
            "total": sum(tokens),
            "avg_per_agent": round(sum(tokens) / len(tokens)) if tokens else None,
            "per_yes": round(sum(tokens) / yes) if tokens and yes else None,
        },
        "verified": {
            "yes_right_share": precision,
            "agent_minutes_per_verified_yes": round(agent_minutes / (yes * precision / 100), 2)
            if precision and yes else None,
        },
    }


def tally_text(m: dict) -> str:
    a, s, f, d, c, t, k, rq = (m["agents"], m["searches"], m["fetches"], m["decisions"], m["contacts_on_yes"],
                               m["time"], m["tokens"], m["retries"])
    so, fo = s["outcomes"], f["outcomes"]
    lines = [
        f"**{m['run']}**: {t['wall_minutes']} min so far" + (" · STOPPED" if m["halted"] else ""),
        f"Config ID: {m.get('config_id') or '-'} · run ID: {m.get('run_id') or '-'}",
        "",
        "| | |",
        "| --- | --- |",
        f"| Agents | {a['working']} working of {a['slots']} slots ({a['working_in_browser']} in the browser, "
        f"up to {a['browser_slots']}) · {a['done']} done · {a['queued']} slices queued"
        + (f" · {a['held']} held" if a["held"] else "")
        + (f" · {a['replaced']} replaced" if a["replaced"] else "") + " |",
        f"| Searches | {s['count']} · {s['avg_seconds'] or '-'} s a step · ok {so['ok']}, blocked {so['blocked']}, "
        f"failed {so['failed']}, empty {so['empty']}" + (f", limited {so['limited']}" if so.get("limited") else "")
        + " |",
        f"| Fetches | {f['count']} · {f['avg_seconds'] or '-'} s a step · blocked {fo['blocked']} "
        f"({pct(fo['blocked'], f['count'])}%), failed {fo['failed']} ({pct(fo['failed'], f['count'])}%), "
        f"empty {fo['empty']} ({pct(fo['empty'], f['count'])}%)"
        + (f", limited {fo['limited']} ({pct(fo['limited'], f['count'])}%): a limit every agent shares"
           if fo.get("limited") else "") + " |",
    ]
    if len(m["fetch_tools"]) > 1:
        lines.append("| Fetches by tool | " + " · ".join(
            f"{tool} {sum(o.values())} (ok {o['ok']})" for tool, o in sorted(m["fetch_tools"].items())) + " |")
    ck = m.get("checks") or {}
    if ck:
        lines.append(f"| Earlier businesses | {ck['businesses']} to check again · {ck['decided']} decided again · "
                     f"{ck['being_checked']} being checked · {ck['waiting']} waiting · {ck['no_decision']} left "
                     f"undecided (their earlier decisions stand) · {ck['check_agents']} check agents |")
    if rq["queued"]:
        line = (f"| Browser retries | {rq['waiting']} waiting · {rq['claimed']} being read · {rq['reread']} re-read, "
                f"{rq['readable_in_browser']} readable in the browser")
        if a["browser"] == "off":
            line += " · browser is off, so these wait for a browser run"
        lines.append(line + " |")
    lines += [
        f"| Businesses | {d['businesses']} ({plural(d['locations'], 'location')}) checked · "
        f"**yes {d['yes_businesses']}** ({plural(d['yes_locations'], 'location')}, "
        f"{pct(d['yes_businesses'], d['businesses'])}% of businesses) · no {d['no_businesses']} "
        f"({plural(d['no_locations'], 'location')}) · {d['yes_locations']} of {plural(d['locations'], 'location')} "
        f"yes · {plural(d['duplicates'], 'duplicate decision')}"
        + (f" · target {d['target']} yes {'locations' if d.get('rows_per') == 'location' else 'businesses'}"
           if d["target"] else "")
        + (f" · {d['earlier_runs_loaded']} from earlier runs skipped" if d["earlier_runs_loaded"] else "") + " |",
    ]
    ex = m.get("expands") or {}
    if ex:
        lines.append(f"| Other locations | {ex['businesses']} yes businesses to follow · {ex['followed']} followed · "
                     f"{ex['being_followed']} being followed · {ex['waiting']} waiting · {ex['locations_followed']} "
                     f"locations found ({'each verified by its own check' if ex['decision'] == 'verify' else 'each takes its business’s yes'}) · "
                     f"{ex['expand_agents']} expand agents |")
    if m["by_method"]:
        lines.append("| Decisions by method | " + " · ".join(
            f"{method}: {v['yes']} yes of {v['decisions']} decisions" for method, v in sorted(m["by_method"].items()))
            + " (decisions, so a business two agents checked counts twice) |")
    if len(m["by_profile"]) > 1:
        lines.append("| By model and effort | " + " · ".join(
            f"{name}: {p['agents']} agents, {p['yes']} yes of {p['decisions']} decisions ({p['yes_rate']}%), "
            f"{p['tokens_per_yes'] or '-'} tokens per yes, {p['agent_minutes_per_yes'] or '-'} agent-min per yes"
            + (f", {p['yes_right_share']}% of rated yes right" if p["yes_right_share"] is not None else "")
            for name, p in sorted(m["by_profile"].items())) + " |")
    for group, label in (("places", "Best places"), ("angles", "Best angles")):
        ranked = sorted(m["yields"][group].items(), key=lambda kv: (-kv[1]["yes"], kv[0]))
        if len(ranked) > 1:
            lines.append(f"| {label} | " + " · ".join(
                f"{name} {y['yes']} yes of {y['decisions']}" for name, y in ranked[:5]) + " |")
    lines += [
        f"| Contacts on yes | email {c['email']} · phone {c['phone']} · website {c['website']} · address {c['address']} · "
        f"contact page {c['contact_page']} · contact form {c['contact_form']} · request form {c['request_form']} |",
        f"| Speed | {t['wall_minutes_per_yes'] or '-'} min per yes (clock) · "
        f"{t['agent_minutes_per_yes'] or '-'} agent-min per yes |",
        f"| Tokens | {k['total'] or '-'} from {k['reported_agents']} finished agents · avg {k['avg_per_agent'] or '-'} "
        f"per agent · {k['per_yes'] or '-'} per yes |",
    ]
    if m["refused_domains"]:
        lines.append("| Most refused | " + ", ".join(f"{dom} {n}" for dom, n in m["refused_domains"]) + " |")
    v = m["verified"]
    if v["yes_right_share"] is not None:
        lines.append(f"| Verified | {v['yes_right_share']}% of rated yes leads were right · "
                     f"{v['agent_minutes_per_verified_yes'] or '-'} agent-min per verified yes |")
    else:
        lines.append("| Verified | not yet: yes is the agents' call until the user rates a sample (`score`) |")
    lines.append("")
    lines.append("Step times include the agent's thinking between steps.")
    return "\n".join(lines)


def metric_rows(m: dict) -> list:
    """The metrics as flat rows, for metrics.csv and the dashboard."""
    rows = []

    def add(group, name, value, unit=""):
        rows.append({"group": group, "metric": name, "value": "" if value is None else value, "unit": unit})

    add("run", "config_id", m.get("config_id", ""))
    add("run", "run_id", m.get("run_id", ""))
    for key, value in m["agents"].items():
        add("agents", key, value, "" if key == "browser" else "agents")
    for kind in ("searches", "fetches"):
        add(kind, "count", m[kind]["count"], kind)
        add(kind, "avg_seconds_per_step", m[kind]["avg_seconds"], "seconds")
        for outcome, value in m[kind]["outcomes"].items():
            add(kind, outcome, value, kind)
    for tool, outcomes in m["fetch_tools"].items():
        for outcome, value in outcomes.items():
            add("fetches_by_tool", f"{tool} {outcome}", value, "fetches")
    for key, value in m["retries"].items():
        add("browser_retries", key, value, "pages")
    for key, value in (m.get("checks") or {}).items():
        add("check_rerun", key, value, "agents" if key == "check_agents" else "businesses")
    for key, value in m["decisions"].items():
        add("decisions", key, value, "" if key == "rows_per" else
            "locations" if "location" in key else "businesses")
    for key, value in (m.get("expands") or {}).items():
        add("expand", key, value, "" if key == "decision" else "agents" if key == "expand_agents" else "businesses"
            if key != "locations_followed" else "locations")
    for method, values in m["by_method"].items():
        add("by_method", f"{method} decisions", values["decisions"], "decisions")
        add("by_method", f"{method} yes", values["yes"], "decisions")
    for name, p in m["by_profile"].items():
        for key, value in p.items():
            add("by_profile", f"{name} {key}", value, "")
    for group, items in m["yields"].items():
        for name, y in items.items():
            add(f"yield_by_{group[:-1]}", f"{name} yes", y["yes"], "decisions")
            add(f"yield_by_{group[:-1]}", f"{name} decisions", y["decisions"], "decisions")
    for key, value in m["contacts_on_yes"].items():
        add("contacts_on_yes", key, value, "businesses")
    for key, value in m["time"].items():
        add("time", key, value, "minutes")
    for key, value in m["tokens"].items():
        add("tokens", key, value, "tokens" if key != "reported_agents" else "agents")
    for domain, value in m["refused_domains"]:
        add("refused_domains", domain, value, "fetches")
    for key, value in m["verified"].items():
        add("verified", key, value, "percent" if key == "yes_right_share" else "minutes")
    return rows


# ---------------------------------------------------------------- earlier runs

def prior_sources(values: list, names: list, new_folder: Path) -> list:
    """Earlier run folders, or CSV files of leads, whose businesses agents skip. auto = every kept run of
    one of these search names: the search's own, and those of the configs it was copied from."""
    found = []
    wanted = {slug(n) for n in names}
    for value in values:
        value = str(value).strip()
        if not value:
            continue
        if value == "auto":
            base = home() / "runs"
            for folder in sorted(base.iterdir()) if base.is_dir() else []:
                if folder.resolve() == new_folder or not (folder / "plan.json").is_file():
                    continue
                if slug(read_json(folder / "plan.json").get("name") or "") in wanted and folder.resolve() not in found:
                    found.append(folder.resolve())
            continue
        path = Path(os.path.expanduser(value)).resolve()
        if path.is_dir() and (path / "leads.csv").is_file():
            found.append(path)
        elif path.is_file() and path.suffix.lower() == ".csv":
            found.append(path)
        else:
            fail(f"--prior {value}: not a run folder or a CSV of leads")
    return found


def prior_rows(source: Path) -> list:
    if source.is_file():
        return read_rows(source)
    final = source / "leads-final.csv"
    return read_rows(final if final.is_file() else source / "leads.csv")


# ---------------------------------------------------------------- saved configs

def configs_dir() -> Path:
    return home() / "configs"


def saved_config(name: str):
    """The saved config of this search name, or None."""
    for suffix in (".toml", ".json"):
        path = configs_dir() / f"{slug(name)}{suffix}"
        if path.is_file():
            return path
    return None


def saved_names() -> list:
    folder = configs_dir()
    return sorted(p.stem for p in folder.glob("*") if p.suffix.lower() in (".toml", ".json")) if folder.is_dir() else []


def config_arg(value: str) -> Path:
    """A config file, or the name of a saved config."""
    path = Path(os.path.expanduser(value)).resolve()
    if path.is_file():
        return path
    found = None if ("/" in value or "\\" in value) else saved_config(Path(value).stem)
    if not found:
        fail(f"no config at {path}, and no saved config named {value!r}. `configs` lists the saved ones.")
    return found


def quiet_config(path: Path) -> dict:
    """A saved config's values, or {} when it can't be read: used only to follow based_on."""
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            return json.loads(text)
        import tomllib
        return tomllib.loads(text)
    except Exception:  # noqa: BLE001 - a broken saved config ends the chain, nothing more
        return {}


def search_family(name: str, based_on: str) -> list:
    """This search's name, then each saved config it was copied from, nearest first."""
    names, parent = [name], one_line(based_on)
    while parent and slug(parent) not in {slug(n) for n in names}:
        names.append(parent)
        path = saved_config(parent)
        parent = one_line(quiet_config(path).get("based_on")) if path else ""
    return names


def with_top_keys(text: str, suffix: str, values: dict) -> str:
    """The config text with top-level keys set, such as a copy's name and based_on; comments are kept."""
    if suffix == ".json":
        data = json.loads(text)
        data.update(values)
        return json.dumps(data, indent=2) + "\n"
    lines = text.splitlines()
    for key, value in values.items():
        first_table = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("[")), len(lines))
        quoted = json.dumps(value)
        for i in range(first_table):
            m = re.match(rf"""^(\s*{key}\s*=\s*)("(?:[^"\\]|\\.)*"|'[^']*')(.*)$""", lines[i])
            if m:
                lines[i] = m.group(1) + quoted + m.group(3)
                break
        else:
            after = next((i + 1 for i in range(first_table) if re.match(r"^\s*name\s*=", lines[i])), None)
            if after is None:
                after = first_table
                while after > 0 and not lines[after - 1].strip():
                    after -= 1
            lines.insert(after, f"{key} = {quoted}")
    return "\n".join(lines) + "\n"


def changed_lines(before: str, after: str) -> int:
    import difflib
    return sum(1 for line in difflib.unified_diff(before.splitlines(), after.splitlines(), n=0, lineterm="")
               if line[:1] in "+-" and not line.startswith(("+++", "---")))


def keep_in_history(path: Path) -> Path:
    """Copy a saved config into configs/history/ before it changes."""
    history = configs_dir() / "history"
    history.mkdir(parents=True, exist_ok=True)
    backup = history / f"{path.stem}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}{path.suffix}"
    shutil.copyfile(path, backup)
    return backup


def log_config_change(stem: str, where: str, changed: int, note: str) -> None:
    history = configs_dir() / "history"
    history.mkdir(parents=True, exist_ok=True)
    with open(history / f"{stem}.log", "a", encoding="utf-8") as handle:
        handle.write(f"{now()}\t{where}\t{changed} lines\t{one_line(note)}\n")


def write_saved_config(name: str, text: str, suffix: str, replacing, where: str, note: str) -> Path:
    """Save a config under its search name, keeping the version it replaces in history. A TOML config is saved with
    every setting the template has (complete_config), so each one shows, even the ones that are off."""
    if suffix.lower() == ".toml":
        text = complete_config(text)[0]
    target = configs_dir() / f"{slug(name)}{suffix}"
    target.parent.mkdir(parents=True, exist_ok=True)
    before = ""
    if replacing:
        before = replacing.read_text(encoding="utf-8")
        keep_in_history(replacing)
        if replacing.resolve() != target.resolve():
            replacing.unlink()
    target.write_text(text, encoding="utf-8")
    log_config_change(target.stem, where, changed_lines(before, text), note)
    return target


def config_clash(name: str, saved: Path, text: str, suffix: str) -> str:
    """The message init stops with when a saved config of this name differs from the run's."""
    import difflib
    before = saved.read_text(encoding="utf-8")
    if suffix == ".toml":  # both as they would be saved now, so the diff shows changed values, not the settings left out
        text = complete_config(text)[0]
    if saved.suffix == ".toml":  # a copy saved before every setting was listed
        before = complete_config(before)[0]
    before = before.splitlines()
    diff = "\n".join(difflib.unified_diff(before, text.splitlines(), f"{saved.name} (saved)",
                                          f"this run's config{suffix}", n=0, lineterm=""))
    return (f"a saved config named {name!r} already exists ({saved}) and differs from this one:\n"
            f"```diff\n{diff}\n```\n"
            "No run folder was made. Ask the user which they want, then run init again with one of:\n"
            f"  --save update       save this version as {name!r}; the saved one goes to configs/history/\n"
            f"  --save-as NEW-NAME  keep {name!r} as it is and save this version as a copy named NEW-NAME "
            f"(based_on {name!r}: its runs skip what {name!r}'s runs checked)")


# ---------------------------------------------------------------- commands: setup

def parse_levels(text: str) -> list:
    """--levels such as 1-2, 4,5 or 2-3,5: confidence levels on the 1 to 5 key."""
    levels = set()
    for part in str(text).replace(" ", "").split(","):
        if not part:
            continue
        low, _, high = part.partition("-")
        try:
            a, b = int(low), int(high or low)
        except ValueError:
            a, b = 0, 0
        if not 1 <= a <= b <= 5:
            fail(f"--levels {text!r}: give levels from 1 to 5, such as 1-2, 4,5 or 2-3,5")
        levels.update(range(a, b + 1))
    return sorted(levels)


def filter_text(decision: str, levels: list) -> str:
    level_part = ""
    if levels:
        level_part = f"at {levels[0]}" if len(levels) == 1 else (
            f"at {levels[0]}-{levels[-1]}" if levels == list(range(levels[0], levels[-1] + 1))
            else "at " + ", ".join(map(str, levels)))
    return " ".join(p for p in ((decision or "yes or no"), level_part) if p)


def customer_hit(row: dict, customer_keys) -> bool:
    """Whether a lead is one of the current customers, listed by website or by name."""
    site = site_key(row.get("website", ""))
    return bool({f"site:{site}" if site else "", f"name:{name_key(row.get('name', ''))}"} & set(customer_keys))


def check_items(sources: list, per: str, decision: str, levels: list, customer_keys: set,
                contacts: bool = False) -> tuple:
    """The earlier businesses a check rerun re-reads, each with its latest decision (a later run's wins), and how
    many were left out as current customers. contacts: only yes leads still missing a contact page or a request
    form, for a contacts rerun that reads their contact pages and forms and keeps each decision."""
    latest = {}
    for source in sources:
        best = {}
        for row in prior_rows(source):
            if not one_line(row.get("name")) and not one_line(row.get("website")):
                continue
            key = lead_key(row, per, KEYS_VERSION)
            level = int(row["confidence"]) if str(row.get("confidence") or "").isdigit() else 0
            if key not in best or level >= best[key][0]:
                best[key] = (level, row)
        for key, (_, row) in best.items():  # a later run's values win; a field it left blank keeps the earlier one
            latest[key] = {**latest.get(key, {}), **{k: v for k, v in row.items() if one_line(v)},
                           "from_run": source.name}
    items, customers = [], 0
    for key, row in latest.items():
        said = (row.get("decision") or "").strip().lower()
        level = str(row.get("confidence") or "").strip()
        if decision and said != decision:
            continue
        if levels and not (level.isdigit() and int(level) in levels):
            continue
        if contacts and one_line(row.get("contact_page")) and one_line(row.get("request_form")):
            continue
        if key in customer_keys or customer_hit(row, customer_keys):
            customers += 1
            continue
        items.append({"key": key, "name": one_line(row.get("name")) or one_line(row.get("website")),
                      "website": one_line(row.get("website")), "address": one_line(row.get("address")),
                      "before": {"decision": said, "confidence": level, "reason": one_line(row.get("reason")),
                                 **{f: one_line(row.get(f)) for f in CHANGE_FIELDS}},
                      "from_run": row["from_run"], "status": "waiting", "by": "", "result": ""})
    return items, customers


def expand_settings(collect: dict, checking: bool) -> dict:
    """What the run does after a yes: follow the business's other locations, and how."""
    cap = collect["expand_cap"]
    return {"on": collect["expand"] == "on" and not checking, "search": collect["expand_search"] == "on",
            "scope": collect["expand_scope"], "cap": None if is_star(cap) else int(cap),
            "decision": collect["expand_decision"]}


def note_saved(saved: Path, where: str) -> bool:
    """Write the settings and option notes a saved TOML config lacks into it, keeping the version before in
    history. No value it sets changes. True when anything was added."""
    if saved.suffix.lower() != ".toml":
        return False
    text = saved.read_text(encoding="utf-8")
    noted = complete_config(text)[0]
    if noted == text:
        return False
    write_saved_config(saved.stem, noted, ".toml", saved, where,
                       "settings left out and option notes added at init; no value it set changed")
    return True


def auto_home(folder: Path, plan: dict, priors: list):
    """The home a "more" run joins with run.join = "auto": the newest earlier run of its search among the runs it
    skips (check reruns aside), resolved to that run's home. None when there is none."""
    search, found = search_of(plan), []
    for source in priors:
        if not source.is_dir() or source == folder or not (source / "plan.json").is_file():
            continue
        try:
            other = read_json(source / "plan.json")
        except (OSError, ValueError):
            continue
        if (other.get("confidence_scale") == "1-5" and not other.get("check_run")
                and other.get("rerun") not in ("check", "contacts") and search_of(other) == search):
            found.append((other.get("created") or "", source.name, source))
    return find_home(max(found)[2]) if found else None


def cmd_init(args) -> None:
    config_path = config_arg(args.config)
    suffix = config_path.suffix.lower()
    text = config_path.read_text(encoding="utf-8")
    cfg = parse_config(text, suffix, str(config_path))
    name = one_line(cfg.get("name")) or config_path.stem
    if args.save_as:
        if args.save:
            fail("give --save update or --save-as NAME, not both")
        new_name = one_line(args.save_as)
        if not new_name or slug(new_name) == slug(name):
            fail(f"--save-as needs a new name; {name!r} is this config's own")
        if saved_config(new_name):
            fail(f"a saved config named {new_name!r} already exists; pick another name, or run with that config")
        text = with_top_keys(text, suffix, {"name": new_name, "based_on": name})
        cfg = parse_config(text, suffix, f"{config_path} saved as {new_name}")
        name = new_name
    # the saved copies carry every setting the template has, each with its option note
    noted, added_settings = complete_config(text) if suffix == ".toml" else (text, [])
    added_notes = [p for p in missing_notes(text) if p not in added_settings] if suffix == ".toml" else []
    if args.fresh and args.prior:
        fail("--fresh skips nothing from earlier runs; leave out --prior")
    checking = bool(args.check)
    if checking and (args.prior or args.fresh or args.pilot):
        fail("--check re-reads earlier businesses; leave out --prior, --fresh and --pilot")
    if (args.decision or args.levels) and not checking:
        fail("--decision and --levels pick which earlier businesses a --check rerun re-reads")
    if args.contacts and not checking:
        fail("--contacts goes with --check: it reads earlier yes leads' contact pages and forms again")
    if args.contacts and args.decision == "no":
        fail("--contacts reads yes leads only; leave out --decision no")
    levels = parse_levels(args.levels) if args.levels else []
    for key in ("browser", "slots", "browser_slots"):
        if getattr(args, key) is not None:
            cfg.setdefault("run", {})[key] = getattr(args, key)
    problems = check_config(cfg)
    if problems:
        fail("the config is missing or has wrong:\n  - " + "\n  - ".join(problems))
    run = run_settings(cfg)
    if args.contacts and not run["contact_reads"]:
        fail("run.budget.contact_reads is 0, so a contacts rerun has no reads to give each lead; set it to 1 or more")
    cfg["criteria"] = core_first(cfg.get("criteria"))
    search = cfg.setdefault("search", {})
    if "blocked_domains" not in search:
        search["blocked_domains"] = list(DEFAULT_BLOCKED)
    collect = collect_settings(cfg)
    extra = [one_line(c).lower().replace(" ", "_") for c in as_list(collect.get("extra_columns")) if one_line(c)]
    if size_of(cfg):
        extra += [c for c in SIZE_COLUMNS if c not in extra]
    per = collect["one_row_per"]
    expand = expand_settings(collect, checking)

    saved = saved_config(name)
    if saved and saved.resolve() == config_path:
        keep = "used"
    elif not saved:
        keep = "new"
    elif same_values(saved.read_text(encoding="utf-8"), saved.suffix.lower(), text, suffix, str(saved)):
        keep = "same"
    elif args.save == "update":
        keep = "update"
    else:
        fail(config_clash(name, saved, text, suffix))
    based_on = one_line(cfg.get("based_on"))
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = args.out or run.get("output_dir") or str(home() / "runs" / f"{stamp}-{slug(name)}")
    folder = Path(os.path.expanduser(out)).resolve()
    if folder.exists() and any(folder.iterdir()):
        fail(f"{folder} already has files; give an empty or new folder with --out")
    family = search_family(name, based_on)
    asked = list(args.prior or []) + as_list(run.get("prior_runs")) + (["auto"] if based_on else [])
    priors = [] if (args.fresh or checking) else prior_sources(asked, family, folder)
    base = config_path.parent
    customers = read_lines_or_list(cfg.get("business", {}).get("current_customers"), base)
    checks, check_sources, customer_skips = [], [], 0
    pick = "yes" if args.contacts else (args.decision or "")
    if checking:
        check_sources = prior_sources(args.check, family, folder)
        checks, customer_skips = check_items(check_sources, per, pick, levels, {entry_key(c) for c in customers},
                                             contacts=args.contacts)
        if not checks:
            fail(f"no earlier business to check: {len(check_sources)} earlier run(s) of {', '.join(family)} found"
                 + (f", and none matches {filter_text(pick, levels)}" if (pick or levels) else "")
                 + (" still missing a contact page or a request form" if args.contacts else "")
                 + ". `runs` lists the kept runs.")
    folder.mkdir(parents=True, exist_ok=True)

    known = read_lines_or_list(cfg.get("check", {}).get("known_answers"), base)
    examples = [str(e) for e in as_list(cfg.get("criteria", {}).get("example_leads"))]
    slices = [] if checking else build_slices(cfg, run)
    if checking:  # a check rerun ends when its businesses are checked, not at the search's yes target
        run["totals"]["target"] = 0
    order = spread_order(slices)
    mix_counts = []
    by_id = {s["id"]: s for s in slices}
    assign_profiles([by_id[i] for i in order], run, mix_counts)
    pilot = order[: args.pilot] if args.pilot else order
    the_id = config_id(name, noted.encode("utf-8"))
    verify = expand["on"] and expand["decision"] == "verify"
    plan = {
        "name": name,
        "created": now(),
        "config": config_path.name,
        "config_id": the_id,
        "run_id": folder.name,
        "based_on": based_on,
        "rerun": "contacts" if args.contacts else ("fresh" if args.fresh else ("check" if checking else "")),
        "check_run": {"from": [str(p) for p in check_sources], "decision": pick, "levels": levels,
                      "businesses": len(checks), "contacts": bool(args.contacts)} if checking else None,
        "one_row_per": per,
        "keys": KEYS_VERSION,
        "columns": (LEAD_COLUMNS + extra + DECISION_COLUMNS + KEY_COLUMNS
                    + (["check_key"] if checking or verify else [])),
        "extra_columns": extra,
        "confidence_scale": "1-5",
        "blocked_domains": [one_line(d).lower() for d in as_list(cfg.get("search", {}).get("blocked_domains"))],
        "collect": {"contact_words": collect["contact_words"], "request_words": collect["request_words"]},
        "expand": expand,
        "run": {**{k: run[k] for k in ("model", "effort", "browser_model", "browser_effort", "split", "totals",
                                       "browser", "slots", "browser_slots", "browser_search_url", "retry_min",
                                       "budget", "retry_budget", "stuck_minutes", "mix", "endless", "new_slices",
                                       "backstop", "slots_auto", "browser_slots_auto", "browser_slots_set",
                                       "contact_reads", "manager", "manager_model", "manager_effort", "join")},
                "mix_counts": mix_counts},
        "check": {"known_answers": known, "example_leads": examples,
                  "rate_sample": int(cfg.get("check", {}).get("rate_sample", 20))},
        "prior": [str(p) for p in priors],
        "slices": slices,
    }
    (folder / f"config{suffix}").write_bytes(noted.encode("utf-8"))
    (folder / "business.md").write_text(business_packet(cfg, customers), encoding="utf-8")
    (folder / "criteria.md").write_text(criteria_packet(cfg, extra, per, collect), encoding="utf-8")
    write_json(folder / "plan.json", plan)
    with open(folder / "leads.csv", "w", newline="", encoding="utf-8-sig") as handle:
        handle.write(csv_line(plan["columns"]))
    with open(folder / "actions.csv", "w", newline="", encoding="utf-8") as handle:
        handle.write(csv_line(ACTION_COLUMNS))

    keys = {entry_key(c): {"name": c, "decisions": [["customer", "customer"]]} for c in customers}
    prior = {}
    for source in priors:
        for row in prior_rows(source):
            if not one_line(row.get("name")) and not one_line(row.get("website")):
                continue
            key = lead_key(row, per, KEYS_VERSION)
            decision = (row.get("decision") or "yes").strip().lower()
            if key in keys and key not in prior:
                continue
            prior[key] = "yes" if decision == "yes" or prior.get(key) == "yes" else "no"
            keys[key] = {"name": one_line(row.get("name")) or row.get("website", ""),
                         "decisions": [["earlier run", prior[key]]]}
    agents = {}
    for slice_id in order:
        s = next(x for x in slices if x["id"] == slice_id)
        agents[slice_id] = new_agent("slice", slice_id, s["mode"], s["budget"],
                                     "queued" if slice_id in pilot else "held")
    state = {
        "halted": None,
        "config_id": the_id,
        "slots": run["slots"],
        "browser_slots": run["browser_slots"],
        "slots_auto": run["slots_auto"],
        "browser_slots_auto": run["browser_slots_auto"],
        "browser_slots_set": run["browser_slots_set"],
        "auto": {"last": ""},
        "backstop": {"since": None, "last_check_in": None, "tokens_ok_until": run["backstop"]["tokens"],
                     "paused": ""},
        "browser": run["browser"],
        "queue": list(pilot),
        "held": [i for i in order if i not in pilot],
        "agents": agents,
        "keys": keys,
        "yes_keys": [],
        "prior": prior,
        "retries": [],
        "next_retry": 1,
        "checks": checks,
        "next_check": 1,
        "expands": [],
        "next_expand": 1,
        "score": None,
        "dashboard": "",
    }
    write_json(folder / "state.json", state)
    noted_saved = False
    if keep in ("new", "update"):
        target = write_saved_config(name, noted, suffix, saved if keep == "update" else None, str(folder),
                                    "updated at init" if keep == "update" else
                                    (f"saved at init as a copy of {based_on}" if args.save_as else "saved at init"))
        plan["saved_config"] = str(target)
    else:
        noted_saved = note_saved(saved, str(folder))
        plan["saved_config"] = str(saved_config(name) or saved)
    write_json(folder / "plan.json", plan)
    write_readme(folder)
    more = bool(args.prior or as_list(run.get("prior_runs")))  # a "more" run: it skips what earlier runs checked
    joined_home = auto_home(folder, plan, priors) if more and not checking and run["join"] == "auto" else None
    join_lines = join_run(folder, joined_home, "auto") if joined_home else []

    print(f"Run folder: {folder}")
    print("It is kept after the run, with the CSV, the workbook and the dashboard link, until the user discards it.")
    print("Made: README.md (the files to keep), business.md, criteria.md, plan.json, leads.csv, actions.csv, state.json, "
          "and a copy of the config")
    print(f"Config ID: {the_id} (the search name and the first 8 hex digits of the SHA-256 of the run folder's "
          f"config{suffix})")
    print({"used": f"Config: the saved config {plan['saved_config']}, as it is.",
           "same": f"Config: matches the saved config {plan['saved_config']}.",
           "new": f"Config saved: {plan['saved_config']}"
                  + (f" (a copy of {based_on!r}: its runs skip what {based_on!r}'s runs checked)" if args.save_as else ""),
           "update": f"Config updated: {plan['saved_config']}; the version it replaced is in configs/history/."}[keep])
    if added_settings:
        print(f"Settings the config left out, added to the saved copies with their defaults so every setting shows "
              f"(the run folder's config and the saved config; your own file is untouched, and no value you set "
              f"changed): {', '.join(added_settings)}.")
    if added_notes or (noted_saved and not added_settings):
        print("Option notes written into the saved copies (the run folder's config and the saved config; your own "
              "file is untouched, and no value changed)" + (f": {', '.join(added_notes)}" if added_notes else "")
              + ".")
    if plan["run"].get("manager") == "agent":
        print(f"Loop: a lead-manager agent ({profile_name(plan['run']['manager_model'], plan['run']['manager_effort'])}) "
              "launches the agents in waves and the main chat stays free for the user: run `manager` to launch it.")
    else:
        print("Loop: the main chat launches the agents with `next` and refills each slot as an agent finishes.")
    if args.fresh:
        print("Fresh rerun: nothing from earlier runs is skipped" + (", only current customers." if customers else "."))
    if checking:
        print(f"{'Contacts' if args.contacts else 'Check'} rerun: {len(checks)} earlier "
              f"{'yes leads to read for contacts again, each keeping its decision' if args.contacts else 'businesses to check again'}"
              + (f" ({filter_text(pick, levels)})" if (pick or levels) and not args.contacts else "")
              + f", from {len(check_sources)} earlier run(s)"
              + (f"; {customer_skips} left out because they are current customers" if customer_skips else "") + ".")
    if customers:
        print(f"Current customers loaded as skips: {len(customers)}")
    if priors:
        print(f"Earlier finds loaded as skips: {len(prior)} businesses from {len(priors)} earlier run(s)"
              + (f" of {', '.join(family)}" if len(family) > 1 else ""))
    elif based_on and not args.fresh:
        print(f"A copy of {based_on!r}: no kept runs of {', '.join(family)} to skip yet.")
    if joined_home:
        print(f'JOINED {joined_home} (run.join = "auto")')
        print(f"This run's leads join {joined_home.name}'s list: one row per location over both, in "
              f"{joined_home / COMBINED} and in {joined_home.name}'s dashboard, which refresh and the dashboard "
              f'commands now build. To keep this run apart: `join "{folder}" --undo`.')
        for line in join_lines[1:]:
            print(line)
    repeats = size_repeats(cfg, extra)
    if repeats:
        print("Size is set in [criteria.size] and said again in: " + "; ".join(repeats)
              + ". Say it once: take size out of those, or agents may read the copies differently.")
    doubled = contact_repeats(extra)
    if doubled:
        print(f"Every lead already has contact_name and contact_title; the extra column(s) {', '.join(doubled)} "
              "repeat them. Take them out of collect.extra_columns.")
    if not checking and not collect["request_words"]:
        print("collect.request_words is empty: agents look for a request form from what My business offers alone. "
              "Fill it from business.offer (see the search playbook) so they know the link words to look for.")
    print()
    print(plan_table(plan, state))
    print()
    if args.pilot and state["held"]:
        print(f"Pilot: {len(pilot)} of {len(slices)} slices queued ({', '.join(pilot)}); "
              f"{len(state['held'])} held until `scale`.")
    print(f'Next: run `python3 "{SCRIPT}" next "{folder}"` and launch the agents it lists.')


def cmd_plan(args) -> None:
    run = run_folder(args.run)
    print(plan_table(load_plan(run), read_json(run / "state.json")))


def budget_text(budget: dict, retry: bool) -> str:
    """The budget line of an agent's prompt; a "*" field has no set number, and the agent decides."""
    named = (("searches", "searches"), ("fetches", "page reads"), ("max_leads", "yes decisions"))
    fixed = [f"{budget[k]} {label}" for k, label in named if budget.get(k) is not None]
    free = [label for k, label in named if budget.get(k) is None]
    text = ", ".join(fixed)
    if free:
        words = free[0] if len(free) == 1 else ", ".join(free[:-1]) + " or " + free[-1]
        text = (text + "; " if text else "") + "no set number of " + words
        text += (". You decide when you are done; `claim` says when nothing is waiting" if retry else
                 ". You decide when your slice is used up: it is used up once new searches stop turning up "
                 "businesses you have not seen")
    return text


BLOCKS = ("slice", "retry", "check", "contacts", "verify", "expand")
SCOPE_TEXT = {"county": "in the same county as the location it was found from",
              "state": "in the same state or province as the location it was found from",
              "country": "in the same country as the location it was found from", STAR: "anywhere"}


def prompt_block(plan: dict, kind: str) -> str:
    """Which job block of the agent prompt an agent gets: its kind, except that a check agent checks earlier
    businesses (a check rerun), reads earlier yes leads' contacts (a contacts rerun) or verifies other locations
    of a yes business (expand with verify)."""
    if kind != "check":
        return kind
    c = plan.get("check_run") or {}
    return "contacts" if c.get("contacts") else ("check" if c else "verify")


def keep_blocks(text: str, wanted: set) -> str:
    """Keep each `<!-- a b -->...<!-- /a b -->` block whose names include a wanted one; drop the rest."""
    def pick(m):
        return m.group(2) if set(m.group(1).split()) & wanted else ""
    return re.sub(r"<!-- ([a-z][a-z ]*) -->\n?(.*?)<!-- /\1 -->\n?", pick, text, flags=re.S)


def contact_reads_text(plan: dict) -> str:
    n = int(plan["run"].get("contact_reads") or 0)
    if not n:
        return "no extra reads for contacts: find them within your page reads"
    return (f"up to {n} extra page read{'s' if n != 1 else ''} for each yes lead, beyond your page reads, to find its "
            "contact page, contact form and request form. Add `--contact` to the `tick` of each")


def cmd_brief(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    if not AGENT_PROMPT.is_file():
        fail(f"the agent prompt is missing: {AGENT_PROMPT}")
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        over = record["status"] in ENDED
        if not over:
            activate(state, agent_id, record)
            record["started"] = record.get("started") or now()
        browser = state["browser"]
        snapshot = json.loads(json.dumps(record))
    if over:
        stop(ended_message(snapshot))

    s = slice_of(plan, snapshot["slice"])
    budget = snapshot["budget"]
    seeds = "\n".join(f"  - {x}" for x in s.get("seeds", [])) or "  - none given; find list pages yourself"
    shares = (f"Slices {', '.join(s['shares_slice_with'])} overlap yours, so run `seen` often and pick results "
              "they haven't.") if s.get("shares_slice_with") else ""
    extra = plan["extra_columns"]
    kind = snapshot["kind"]
    retry = kind == "retry"
    expand = plan.get("expand") or {}
    if kind == "expand":
        refused = ("A page that refuses you or shows nothing gets one try. Log it with its outcome and move on to "
                   "the business's other pages; record no location that rests only on that page.")
    elif kind == "check":
        refused = ("A page that refuses you or shows nothing gets one try. Log it with its outcome and record "
                   "nothing that rests only on that page. If you can't read the business's own site, run `claim` "
                   "for the next one: " + ("its earlier decision stands." if browser == "off" else
                                            "a browser agent re-reads it."))
    elif browser == "off":
        refused = ("A page that refuses you or shows nothing gets one try. Log it and move on, and decide from "
                   "what else you read.")
    else:
        refused = ("A page that refuses you or shows nothing gets one try. Log it with its outcome and move on: "
                   "a browser agent re-reads it later. Record no decision that rests only on that page.")
    values = {
        "AGENT_ID": agent_id,
        "RUN_DIR": str(run),
        "LEADBOOK": str(SCRIPT),
        "PLACES": "; ".join(s.get("places", [])) or "anywhere the criteria allow",
        "ANGLES": "; ".join(s.get("angles", [])) or "your choice, from the keywords",
        "SEEDS": seeds,
        "SHARES": shares,
        "BUDGET": budget_text(budget, kind != "slice"),
        "SEARCH_URL": plan["run"]["browser_search_url"],
        "REFUSED": refused,
        "CONFIDENCE": confidence_text(),
        "NO_BROWSER": ("run `done` with the note `no browser tools` and send your final reply: the web tools "
                       "already failed on these pages." if retry else
                       "use WebSearch and WebFetch instead, add `--via web` to every tick, and say so in your "
                       "final reply."),
        "EXTRA": (" " + " ".join(f'--set {c}="..."' for c in extra)) if extra else "",
        "CONTACT_READS": contact_reads_text(plan),
        "PER_BUSINESS": plural(check_reads_per(plan), "read"),
        "SCOPE": SCOPE_TEXT.get(expand.get("scope"), "anywhere"),
        "CAP": ("every other location it has" if expand.get("cap") is None else
                f"up to {expand.get('cap')} other location{'s' if expand.get('cap') != 1 else ''} of each business"),
        "EXPAND_SEARCH": ("You may also search for them: the business's name with \"locations\" and a place. "
                          "`tick` every search." if expand.get("search") else
                          "Don't search: read only the business's own site, its locations or find-us page first."),
        "EXPAND_DECISION": ("Each location you record takes the business's yes." if expand.get("decision") != "verify"
                            else "Each location you record goes to another agent, who reads it and decides it."),
        "BUSINESS": (run / "business.md").read_text(encoding="utf-8").strip(),
        "CRITERIA": (run / "criteria.md").read_text(encoding="utf-8").strip(),
    }
    text = AGENT_PROMPT.read_text(encoding="utf-8").split("<!-- prompt -->", 1)[-1]
    text = keep_blocks(text, {prompt_block(plan, kind), snapshot["mode"]})
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    print(re.sub(r"\n{3,}", "\n\n", text).strip())


# ---------------------------------------------------------------- commands: agents

def queue_retry(state: dict, plan: dict, agent_id: str, url: str, outcome: str, lead: str,
                check_key: str = "") -> bool:
    """Add a page the web tools could not read to the browser retry queue, once. A page of a business a check
    run re-reads keeps that business's key, so the browser agent's decision lands on it."""
    domain = domain_of(url)
    if not domain or on_host(domain, SOCIAL_HOSTS) or on_host(domain, plan.get("blocked_domains", [])):
        return False
    key = url_key(url)
    if any(url_key(item["url"]) == key for item in state["retries"]):
        return False
    item = {"url": url, "outcome": outcome, "from_agent": agent_id, "lead": one_line(lead),
            "status": "waiting", "by": "", "result": "", "queued_at": now()}
    if check_key:
        item["check_key"] = check_key
        item["lead"] = item["lead"] or next((c["name"] for c in state.get("checks", []) if c["key"] == check_key), "")
    state["retries"].append(item)
    return True


def cmd_observe(args) -> None:
    """What a page read really returned, from the plugin's read hook: `tick` uses it over an agent's own "ok"."""
    run = run_folder(args.run)
    url = first_url(args.url)
    if not url or args.outcome not in OUTCOMES:
        fail(f"observe needs a URL and one of: {', '.join(OUTCOMES)}")
    with editing(run) as state:
        agent_id, _ = agent_record(state, args.agent)
        state.setdefault("observed", {})[url_key(url)] = {"agent": agent_id, "outcome": args.outcome,
                                                          "note": one_line(args.note)[:160], "at": now()}
    print(f"observed {args.outcome}: {url}")


def cmd_tick(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    field = KINDS[args.kind]
    url = first_url(args.note)
    queued = False
    allowance = int(plan["run"].get("contact_reads") or 0)
    contacts_run = bool((plan.get("check_run") or {}).get("contacts"))
    contact_text, corrected, outcome = "", "", args.outcome
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        if record["status"] in ENDED:
            message = ended_message(record)
        else:
            message = ""
            via = args.via or record["mode"]
            tool = TOOL_NAMES[via][args.kind]
            seen = (state.get("observed") or {}).get(url_key(url)) if args.kind == "fetch" and url else None
            if seen and seen["agent"] == agent_id and seen["outcome"] != "ok" and outcome == "ok" and via == "web":
                outcome = seen["outcome"]  # the read hook saw what the tool really returned
                corrected = f" (the read hook saw {seen['note'] or seen['outcome']}, so this read counts as {outcome})"
            activate(state, agent_id, record)
            seconds = step(record)
            bonus = False
            if args.contact and args.kind == "fetch" and not contacts_run:
                lead = name_key(args.lead) or domain_of(url) or "?"
                used = record.setdefault("contact_reads", {}).get(lead, 0)
                if used < allowance:
                    record["contact_reads"][lead], bonus = used + 1, True
                    contact_text = f" (contact read {used + 1} of {allowance} for this business, not counted)"
                else:
                    contact_text = (f" (this business has had its {allowance} contact read"
                                    f"{'s' if allowance != 1 else ''}: this one counts as a page read)")
            if not bonus:
                record[field] += 1
            if record["kind"] == "check" and record.get("check_key"):
                record["check_reads"] = record.get("check_reads", 0) + 1
                if contacts_run and args.kind == "fetch" and record["check_reads"] >= allowance:
                    contact_text = (" LIMIT: that was this business's last read. Record what you found with "
                                    "`add ... --decision keep`, then run `claim` for the next.")
            if record["kind"] == "expand" and record.get("expand_key"):
                record["expand_reads"] = record.get("expand_reads", 0) + 1
            if args.kind == "fetch" and url:
                if outcome == "ok":
                    record["reads"][url_key(url)] = tool
                claimed = record.get("claimed")
                if claimed and url_key(url) == url_key(claimed):
                    for item in state["retries"]:
                        if item["status"] == "claimed" and item["by"] == agent_id:
                            item["status"], item["result"] = "done", outcome
                    record["claimed"] = None
                elif via == "web" and outcome in RETRY_OUTCOMES and record["kind"] != "retry":
                    queued = queue_retry(state, plan, agent_id, url, outcome, args.lead or "",
                                         record.get("check_key") or "" if record["kind"] == "check" else "")
            log_action(run, agent_id, args.kind, outcome, seconds, tool,
                       (args.note or "") + (" [contact read]" if bonus else ""))
            over = stop_reason(plan, state)
            searches_left = left_of(record["budget"], "searches", record["searches"])
            fetches_left = left_of(record["budget"], "fetches", record["fetches"])
            fetch_budget = record["budget"]["fetches"]
            browser = state["browser"]
    if message:
        stop(message)
    if over:
        stop(over + ". Run `done`, then send your final reply.")
    if fetches_left is not None and fetches_left <= 0:
        stop(f"that was your last fetch ({fetch_budget}). Record any decision you can still make "
             "from what you read, run `done`, then send your final reply.")
    note = " (queued for a browser agent to re-read)" if queued and browser != "off" else ""
    fetch_text = "no set number of fetches" if fetches_left is None else f"{fetches_left} fetches left"
    if args.kind == "search" and searches_left is not None and searches_left <= 0:
        print(f"LIMIT: that was your last search. Fetch and decide the candidates you already have "
              f"({fetch_text}), then finish.{note}")
        return
    search_text = "no set number of searches" if searches_left is None else f"{max(searches_left, 0)} searches left"
    print(f"ok: {search_text}, {fetch_text}{note}{contact_text}{corrected}")
    if outcome == "limited":
        first = ("read the candidates you already have, then try one search" if args.kind == "search" else
                 "don't retry that page; run your other searches, then try one read")
        print(f"LIMIT: a limit every agent shares refused that step, so the run is going too fast. Now {first}. "
              f"If that is `limited` too, run `done` with the note `limited`.")


def link_problem(flag: str, value: str, website: str, sources: str) -> str:
    """Why a contact page, contact form or request form URL can't be recorded, or ''. It must be a full http(s)
    URL on the lead's own site, or a page the agent read and listed in --sources: never a guessed one."""
    if not re.fullmatch(r"https?://[^\s]+\.[^\s]+", value):
        return (f"{flag} must be the full URL (http or https) of a page you read, or saw linked on one; "
                "leave it out rather than guess")
    listed = url_key(value) in {url_key(u) for u in sources.split()}
    if listed or same_site(value, website):
        return ""
    return (f"{flag} {value} is not on the business's own site ({website or 'no --website given'}) and not in "
            "--sources: record a page on its own site, or list the form's page in --sources once you have read it")


def lead_fields(args) -> tuple:
    """The lead's own fields from add's or location's flags, checked, and any notes to print."""
    notes = []
    sources = " ".join(one_line(args.sources).replace(",", " ").split())
    fields = {"name": one_line(args.name), "website": one_line(args.website), "email": one_line(args.email),
              "phone": one_line(args.phone), "address": one_line(args.address),
              "locations": one_line(args.locations), "contact_name": one_line(args.contact_name),
              "contact_title": one_line(args.contact_title)}
    for column in LINK_COLUMNS:
        flag = "--" + column.replace("_", "-")
        value = one_line(getattr(args, column))
        if value:
            problem = link_problem(flag, value, fields["website"], sources)
            if problem:
                fail(problem)
        fields[column] = value
    if fields["contact_form"] and url_key(fields["contact_form"]) == url_key(fields["contact_page"]):
        fields["contact_form"] = ""
        notes.append("the contact form is on the contact page, so contact_form is left blank")
    total = one_line(args.locations_total)
    if total and not (total.isdigit() and int(total) >= 1):
        fail("--locations-total must be a whole number from 1: the total locations the business says it has, even "
             "when you read only some. Leave it out when no page says.")
    fields["locations_total"] = str(int(total)) if total else ""
    fields["other_contacts"] = "; ".join(p.strip() for p in (args.other_contacts or "").split(";") if p.strip())
    return fields, sources, notes


def customer_keys(state: dict) -> set:
    return {k for k, e in state["keys"].items() if any(who == "customer" for who, _ in e["decisions"])}


def queue_expand(state: dict, plan: dict, row: dict) -> bool:
    """After a yes, queue its business for an expand agent to follow its other locations, once per business."""
    expand = plan.get("expand") or {}
    if not expand.get("on") or row.get("decision") != "yes" or row.get("found_via") == "expand":
        return False
    if row.get("locations_total") == "1":
        return False
    business = business_key(row)
    expands = state.setdefault("expands", [])
    if any(e["business"] == business for e in expands):
        return False
    expands.append({"business": business, "from": location_key(row), "name": row["name"],
                    "website": row["website"], "address": row["address"], "decision": row["decision"],
                    "confidence": row["confidence"], "reason": row["reason"], "status": "waiting", "by": "",
                    "followed": 0, "queued_at": now()})
    return True


def record_row(run: Path, plan: dict, state: dict, agent_id: str, record: dict, row: dict, key: str,
               sources: str) -> tuple:
    """Append one decision to leads.csv and count it: the shared part of add and location."""
    entry = state["keys"].get(key)
    prior = sorted({who for who, _ in entry["decisions"]}) if entry else []
    activate(state, agent_id, record)
    seconds = step(record)
    tools = []
    for source in sources.split():
        tool = record["reads"].get(url_key(source)) or FROM_RESULTS[record["mode"]]
        if tool not in tools:
            tools.append(tool)
    row["tools"] = "; ".join(tools)
    row["agent"] = agent_id
    with open(run / "leads.csv", "a", newline="", encoding="utf-8") as handle:
        handle.write(csv_line([row.get(c, "") for c in plan["columns"]]))
    decision = row["decision"]
    state["keys"].setdefault(key, {"name": row["name"], "decisions": []})["decisions"].append([agent_id, decision])
    record[decision] += 1
    if decision == "yes" and key not in state["yes_keys"]:
        state["yes_keys"].append(key)
    log_action(run, agent_id, "decision", decision, seconds, row["tools"], row["name"])
    return prior


GENERIC_NAME_WORDS = {"the", "and", "of", "a", "an", "at", "in", "on", "by", "for", "inc", "llc", "ltd", "co", "corp",
                      "company", "group", "store", "stores", "shop", "shops", "market", "markets", "center", "centre",
                      "service", "services"}


def name_words(name: str) -> set:
    """The words of a business's name that tell it apart: lower case, without words most names share."""
    return {w for w in re.findall(r"[a-z0-9]+", (name or "").lower().replace("'", "")) if w not in GENERIC_NAME_WORDS}


def same_business(row: dict, item: dict) -> bool:
    """Whether a check agent's row is the business `claim` gave it: the same site, or a name word in common.
    Only a clear difference counts against it, so a business that moved to a new site still records."""
    mine, theirs = site_key(row.get("website", "")), site_key(item.get("website", ""))
    if mine and theirs and (mine == theirs or mine.endswith("." + theirs) or theirs.endswith("." + mine)):
        return True
    a, b = name_words(row.get("name", "")), name_words(item.get("name", ""))
    if a & b:
        return True
    if mine and theirs:
        return False  # different sites and no name in common
    return not (a and b)  # one side has no site: only two names with nothing in common count against it


def cmd_add(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    decision = args.decision.strip().lower()
    if decision not in ("yes", "no", "keep"):
        fail("--decision must be yes or no (keep: in a contacts rerun, the earlier decision stands)")
    keep = decision == "keep"
    confidence = None
    if args.confidence is None and not keep:
        fail("--confidence is required: a whole number from 1 to 5 (the key in your prompt)")
    if args.confidence is not None:
        try:
            confidence = int(round(float(args.confidence)))
        except ValueError:
            fail("--confidence must be a whole number from 1 to 5 (the key in your prompt)")
        if not 1 <= confidence <= 5:
            fail("--confidence must be from 1 to 5 (the key in your prompt)")
    if decision == "yes" and confidence == 1:
        fail("a yes can't be a 1: a yes needs a read of the business's own page. Read it, or record no")
    if not one_line(args.name):
        fail("--name is required")
    if not keep and not one_line(args.reason):
        fail("--reason is required: one sentence naming the evidence")
    fields, sources, notes = lead_fields(args)
    if not sources:
        fail("--sources is required: the URLs you read")

    row = {c: "" for c in plan["columns"]}
    row.update(fields)
    row.update({"decision": decision, "confidence": "" if confidence is None else str(confidence),
                "reason": one_line(args.reason), "sources": sources, "checked_at": now(), "found_via": "search",
                "run_id": run_id_of(run, plan), "config_id": config_id_of(run, plan)})
    for pair in args.set or []:
        column, _, value = pair.partition("=")
        column = column.strip().lower()
        if column not in plan["extra_columns"]:
            fail(f"--set {column!r} is not a column; extra columns are: {', '.join(plan['extra_columns']) or 'none'}")
        row[column] = one_line(value)
    row["business_key"], row["location_key"] = business_key(row), location_key(row)
    contacts_run = bool((plan.get("check_run") or {}).get("contacts"))

    kept = ""
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        check_key = record.get("check_key") if record["kind"] in ("check", "retry") else None
        item = next((c for c in state.get("checks", []) if c["key"] == check_key), None) if check_key else None
        if check_key:
            row["check_key"] = check_key
        if item and item.get("found_via"):
            row["found_via"], row["location_of"] = item["found_via"], item.get("location_of", "")
        if contacts_run and item:  # a contacts rerun reads contacts only: the earlier decision stands
            before = item["before"]
            row["decision"] = before["decision"] if before["decision"] in ("yes", "no") else "yes"
            row["confidence"], row["reason"] = before["confidence"], before["reason"] or row["reason"]
            kept = f"kept the earlier decision, {row['decision']} {row['confidence']}".rstrip()
        key = plan_key(plan, row)
        entry = state["keys"].get(key)
        if record["status"] in ENDED:
            outcome = "ended"
        elif record["kind"] == "check" and not check_key:
            outcome = "unclaimed"
        elif record["kind"] == "check" and item and not same_business(row, item):
            outcome, claimed = "mismatch", dict(item)
        elif record["kind"] == "expand":
            outcome = "expand"
        elif row["decision"] == "keep":
            outcome = "keep"
        elif (entry and any(who == "customer" for who, _ in entry["decisions"])) or \
                customer_hit(row, customer_keys(state)):
            outcome = "customer"
        else:
            outcome = "recorded"
            row["method"] = record["kind"] if record["kind"] in ("retry", "check") else record["mode"]
            prior = record_row(run, plan, state, agent_id, record, row, key, sources)
            if check_key:
                for c in state.get("checks", []):
                    if c["key"] == check_key:
                        c["status"], c["result"] = "done", row["decision"]
                for r in state["retries"]:  # the business is decided: its refused pages need no browser read
                    if r.get("check_key") == check_key and r["status"] == "waiting":
                        r["status"], r["result"] = "skipped", "decided by another agent"
                record["check_key"] = None
            queued = queue_expand(state, plan, row)
            over = stop_reason(plan, state)
            mine, cap = record["yes"], record["budget"]["max_leads"]
        snapshot = json.loads(json.dumps(record))
    if outcome == "ended":
        stop(ended_message(snapshot))
    if outcome == "unclaimed":
        fail("nothing to record: a check agent records only the business `claim` gave it, once. Run `claim` "
             "for the next one.")
    if outcome == "mismatch":
        site = site_key(claimed.get("website", "")) or "no site known"
        fail(f"you hold {claimed['name']} ({site}), and this row is {row['name']} "
             f"({site_key(row.get('website', '')) or 'no site'}): record only the business `claim` gave you, "
             "with its own details. If you could not read it, run `claim --skip \"why\"` for the next one.")
    if outcome == "expand":
        fail("an expand agent records each other location with `location`, not `add`")
    if outcome == "keep":
        fail("--decision keep is for a contacts rerun only: decide yes or no")
    if outcome == "customer":
        print(f"skipped: {row['name']} is already a customer")
        return
    note = f" (already checked by {', '.join(prior)})" if prior else ""
    print(f"recorded {row['decision']}: {row['name']}{note}" + (f" ({kept})" if kept else ""))
    for text in notes + (["its other locations are queued for an expand agent"] if queued else []):
        print(f"note: {text}")
    if over:
        stop(over + ". Run `done`, then send your final reply.")
    if cap is not None and mine >= int(cap):
        stop(f"you recorded your {cap} yes leads. Run `done`, then send your final reply.")


def in_scope(scope: str, home_address: str, address: str) -> str:
    """Why a followed location is outside the expand scope, or '' (only a state or province leadbook can read
    from both addresses is checked; the agent judges county and country)."""
    if scope != "state":
        return ""
    _, here = place_of(home_address)
    _, there = place_of(address)
    if here and there and here != there:
        return f"outside the scope (the same state or province): the location followed from is in {here.upper()}"
    return ""


def cmd_location(args) -> None:
    """An expand agent records one other location of the business it claimed."""
    run = run_folder(args.run)
    plan = load_plan(run)
    expand = plan.get("expand") or {}
    fields, sources, notes = lead_fields(args)
    if not fields["address"]:
        fail("--address is required: the other location's address, as its page gives it")
    if not sources:
        fail("--sources is required: the URLs that show this location")
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        item = next((e for e in state.get("expands", []) if e["business"] == record.get("expand_key")), None)
        message, outcome, queued_check = "", "", False
        if record["status"] in ENDED:
            message = ended_message(record)
        elif record["kind"] != "expand" or not item:
            outcome = "unclaimed"
        else:
            activate(state, agent_id, record)
            row = {c: "" for c in plan["columns"]}
            row.update({k: v for k, v in fields.items() if v})
            row["name"] = fields["name"] or item["name"]
            row["website"] = fields["website"] or item["website"]
            row.update({"sources": sources, "checked_at": now(), "found_via": "expand", "location_of": item["from"],
                        "run_id": run_id_of(run, plan), "config_id": config_id_of(run, plan), "method": "expand"})
            for pair in args.set or []:
                column, _, value = pair.partition("=")
                if column.strip().lower() in plan["extra_columns"]:
                    row[column.strip().lower()] = one_line(value)
            row["business_key"], row["location_key"] = business_key(row), location_key(row)
            key = plan_key(plan, row)
            outside = in_scope(expand.get("scope", STAR), item["address"], row["address"])
            cap = expand.get("cap")
            if key == item["from"] or key in state["keys"]:
                outcome = "known"
            elif outside:
                outcome, message = "outside", outside
            elif cap is not None and item["followed"] >= cap:
                outcome = "cap"
            elif expand.get("decision") == "verify":
                outcome = "queued"
                item["followed"] += 1
                state.setdefault("checks", []).append(
                    {"key": key, "name": row["name"], "website": row["website"], "address": row["address"],
                     "before": {"decision": "", "confidence": "", "reason": "",
                                **{f: row.get(f, "") for f in CHANGE_FIELDS}},
                     "from_run": "expand", "found_via": "expand", "location_of": item["from"],
                     "status": "waiting", "by": "", "result": ""})
                state["keys"][key] = {"name": row["name"], "decisions": [[agent_id, "to verify"]]}
                queued_check = True
                step(record)
                log_action(run, agent_id, "location", "queued", None, "", row["address"])
            else:
                outcome = "recorded"
                item["followed"] += 1
                row.update({"decision": item["decision"], "confidence": item["confidence"],
                            "reason": f"Another location of {item['name']}, followed from {item['from']}, which was "
                                      f"decided {item['decision']}: {item['reason']}"})
                record_row(run, plan, state, agent_id, record, row, key, sources)
            over = stop_reason(plan, state)
            followed, cap_text = item["followed"], limit_text(cap)
    if message and not outcome:
        stop(message)
    if outcome == "unclaimed":
        fail("nothing to follow: run `claim` first; `location` records another location of the business it gave you")
    if outcome == "known":
        print(f"already recorded: {fields['address']}. Not counted against the cap.")
        return
    if outcome == "outside":
        print(f"not recorded: {message}.")
        return
    if outcome == "cap":
        print(f"CAP: {followed} other locations recorded for this business, its cap ({cap_text}). Run `claim` for "
              "the next business.")
        return
    print(("queued for another agent to verify" if queued_check else "recorded yes (the business's decision)")
          + f": {fields['address']} · {followed} of {cap_text} followed for this business")
    for text in notes:
        print(f"note: {text}")
    if over:
        stop(over + ". Run `done`, then send your final reply.")


def cmd_claim(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    contacts_run = bool((plan.get("check_run") or {}).get("contacts"))
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        message, item = "", None
        checking = record["kind"] == "check"
        expanding = record["kind"] == "expand"
        held = None
        if record["status"] in ENDED:
            message = ended_message(record)
        elif checking and record.get("check_key") and not args.skip and not stop_reason(plan, state) and \
                not any(r.get("check_key") == record["check_key"] for r in state["retries"]):  # not sent to the browser
            # one business at a time: the one claimed last is recorded, or skipped on purpose, before the next
            held = next((c for c in state.get("checks", []) if c["key"] == record["check_key"]), None) or \
                {"name": record["check_key"]}
        else:
            activate(state, agent_id, record)
            step(record)
            if checking:
                for c in state.get("checks", []):  # the business claimed last, left undecided, counts as handled
                    if c["status"] == "claimed" and c["by"] == agent_id:
                        c["status"] = "no decision"
                        if args.skip:
                            c["result"] = "skipped: " + one_line(args.skip)
                record["check_reads"] = 0
            elif expanding:
                for e in state.get("expands", []):  # the business claimed last counts as followed
                    if e["status"] == "claimed" and e["by"] == agent_id:
                        e["status"] = "done"
                record["expand_key"], record["expand_reads"] = None, 0
            else:
                for retry in state["retries"]:  # the last page claimed counts as handled
                    if retry["status"] == "claimed" and retry["by"] == agent_id:
                        retry["status"], retry["result"] = "done", retry["result"] or "not logged"
                record["claimed"] = None
            record["check_key"] = None
            over = stop_reason(plan, state)
            if over:
                message = over + ". Run `done`, then send your final reply."
            elif record["budget"]["fetches"] is not None and record["fetches"] >= int(record["budget"]["fetches"]):
                message = "you used your reads. Run `done`, then send your final reply."
            else:
                pool = (state.get("checks", []) if checking else
                        state.get("expands", []) if expanding else state["retries"])
                item = next((r for r in pool if r["status"] == "waiting"), None)
                if item:
                    item["status"], item["by"] = "claimed", agent_id
                    if checking:
                        record["check_key"] = item["key"]
                    elif expanding:
                        record["expand_key"] = item["business"]
                    else:
                        record["claimed"] = item["url"]
                        record["check_key"] = item.get("check_key") or None
                    item = dict(item)
                else:
                    what = "businesses" if (checking or expanding) else "pages"
                    message = f"no {what} are waiting. Run `done`, then send your final reply."
    if held:
        fail(f"you still hold {held['name']}: record it with `add` first"
             + (" (`--decision keep` in a contacts rerun)" if contacts_run else "")
             + ", or, if you could not read it, run `claim --skip \"why\"` to pass it on and take the next.")
    if message:
        stop(message)
    where = f" ({item['address']})" if item.get("address") else ""
    site = (f"its site: {item['website']}" if item.get("website") else
            "no site known: find its own site with one search for the name and its town")
    if expanding:
        known = sorted({r["address"] for r in read_rows(run / "leads.csv")
                        if r.get("address") and business_key(r) == item["business"]})
        print(f"EXPAND: {item['name']}{where} · {site} · already recorded: " + ("; ".join(known) or "none"))
        return
    if checking:
        what = (f" · a location of {item['location_of']}, found by {item['found_via']}"
                if item.get("found_via") == "expand" else "")
        print(f"CHECK: {item['name']}{where} · {site}{what}")
        return
    context = f" (for {item['lead']})" if item["lead"] else ""
    again = ""
    if item.get("check_key"):
        again = (" This is a contacts rerun: record only that business's contact page, forms and contact details, "
                 "once, with `--decision keep`." if contacts_run else
                 " This business is one the run checks again: record only that business, once.")
    print(f"READ: {item['url']}{context}. The web tools got `{item['outcome']}` from it.{again}")


def cmd_done(args) -> None:
    run = run_folder(args.run)
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        activate(state, agent_id, record)
        step(record)
        release_claim(state, agent_id, record)
        if record["status"] != "replaced":
            record["status"] = "done"
        record["finished"] = record.get("finished") or now()
        record["note"] = one_line(args.note or "")[:500]
        log_action(run, agent_id, "done", "ok", None, "", args.note or "")
        u = dict(record)
    print(f"done: {agent_id} logged {u['searches']} searches, {u['fetches']} fetches, "
          f"{u['yes']} yes, {u['no']} no")


def cmd_seen(args) -> None:
    run = run_folder(args.run)
    state = read_json(run / "state.json")
    needle = norm(args.grep or "")
    lines = []
    for key, entry in state["keys"].items():
        if needle and needle not in norm(entry["name"]) and needle not in key:
            continue
        verdicts = "/".join(sorted({d for _, d in entry["decisions"]}))
        who = ", ".join(sorted({w for w, _ in entry["decisions"]}))
        lines.append(f"{verdicts:8} | {entry['name']} | {key.split(':', 1)[1]} | {who}")
    lines.sort(key=lambda ln: ln.split(" | ")[1].lower())
    decided = sum(1 for e in state["keys"].values() if any(w not in ("customer", "earlier run")
                                                            for w, _ in e["decisions"]))
    earlier = len(state.get("prior", {}))
    print(f"{decided} checked this run, {len(state['yes_keys'])} yes"
          + (f", {earlier} from earlier runs" if earlier else "")
          + (", run stopped" if state.get("halted") else "")
          + ". Skip everything listed. Columns: decision | name | site or name | who")
    for line in lines[: args.limit]:
        print(line)
    if len(lines) > args.limit:
        print(f"... and {len(lines) - args.limit} more; use --grep to look one up")


# ---------------------------------------------------------------- commands: the manager

def launch_line(agent_id: str, record: dict, plan: dict, run: Path) -> dict:
    """What the main chat launches for one agent; records the model and effort on the agent."""
    r = plan["run"]
    if record["kind"] == "retry":
        model, effort = r["browser_model"], r["browser_effort"]
    elif record.get("model"):
        model, effort = record["model"], record["effort"]
    else:
        s = slice_of(plan, record["slice"])
        if record["mode"] == "browser" and not s.get("profile_set"):
            model, effort = r["browser_model"], r["browser_effort"]
        else:
            model, effort = s.get("model") or r["model"], s.get("effort") or r["effort"]
    record["model"], record["effort"] = model, effort
    return {
        "agent": agent_id,
        "kind": record["kind"],
        "mode": record["mode"],
        "model": model,
        "effort": effort,
        "agent_type": "lead-reader" if record["mode"] == "browser" else "lead-searcher",
        "description": f"lead-finder {agent_id} · {profile_name(model, effort)}",
        "prompt": f'You are lead-finder agent {agent_id}. Run `python3 "{SCRIPT}" brief "{run}" --agent {agent_id}` '
                  "and follow what it prints, exactly.",
    }


def sync_browser_slots(state: dict) -> None:
    """Keep the browser slots inside the slots: "*" follows them up to BROWSER_CAP, a set number stays as set."""
    if state.get("browser_slots_auto"):
        state["browser_slots"] = min(BROWSER_CAP, state["slots"])
    else:
        wanted = state.get("browser_slots_set")
        state["browser_slots"] = min(state["browser_slots"] if wanted is None else wanted, state["slots"])


def later(minutes: float) -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def pace(state: dict, run: Path) -> tuple:
    """Watch for steps a shared limit refused (`limited`). With slots = "*", shrink on them and grow after a
    clean stretch; with a set number, suggest a lower one. Returns ("SCALED" or "LIMITED", why) or ("", "")."""
    auto = state.setdefault("auto", {"last": ""})
    steps = [a for a in read_rows(run / "actions.csv") if a["kind"] in KINDS]
    if auto.get("hold_until"):
        if dt.datetime.now(dt.timezone.utc) < (parse_time(auto["hold_until"]) or dt.datetime.min.replace(
                tzinfo=dt.timezone.utc)):
            return "", ""  # holding after a change
        auto["hold_until"] = None
        auto["from_step"] = len(steps)  # steps logged during the hold came from the old pace
    recent = steps[auto.get("from_step", 0):]
    limited = sum(1 for a in recent if a["outcome"] == "limited")
    slots = state["slots"]
    lower = max(AUTO_SLOTS_MIN, math.floor(slots * AUTO_SHRINK_TO))
    if limited >= AUTO_SHRINK_AT:
        auto["hold_until"], auto["changed_at"] = later(AUTO_HOLD_MINUTES), now()
        if not state.get("slots_auto"):
            auto["last"] = (f"{limited} searches and fetches hit a limit every agent shares (WebFetch's safety "
                            f"check, a 429 or a usage limit): the run is going too fast. Lower the slots with "
                            f'`scale "{run}" --slots {lower}` and tell the user in one line')
            return "LIMITED", auto["last"]
        if slots <= AUTO_SLOTS_MIN:
            return "", ""
        auto["ceiling"] = max(AUTO_SLOTS_MIN, slots - AUTO_SLOTS_STEP)
        state["slots"] = lower
        auto["last"] = (f"slots {slots} → {lower}: {limited} searches and fetches hit a limit every agent shares. "
                        f"Nothing changes for {AUTO_HOLD_MINUTES} minutes, then the slots may grow back to "
                        f"{auto['ceiling']} at most")
        sync_browser_slots(state)
        return "SCALED", auto["last"]
    if not state.get("slots_auto") or len(recent) < AUTO_WINDOW:
        return "", ""
    active = sum(1 for a in state["agents"].values() if a["status"] in ACTIVE)
    top = min(SLOT_CAP, auto.get("ceiling") or SLOT_CAP)
    since = minutes_since(auto.get("changed_at") or recent[0]["time"]) or 0
    if since < AUTO_GROW_MINUTES or slots >= top or len(state["queue"]) <= slots - active:
        return "", ""
    new = min(top, slots + AUTO_SLOTS_STEP)
    state["slots"] = new
    auto["from_step"], auto["changed_at"] = len(steps), now()
    auto["last"] = (f"slots {slots} → {new}: no limits in the last {len(recent)} searches and fetches, and "
                    f"{len(state['queue'])} slices are waiting")
    sync_browser_slots(state)
    return "SCALED", auto["last"]


def tokens_used(state: dict) -> int:
    return sum(a["tokens"] or 0 for a in state["agents"].values())


def check_in_due(plan: dict, state: dict) -> str:
    """The backstop: why the run should pause and ask the user to keep going, or ''."""
    b = state.get("backstop")
    if not b:
        return ""
    if b.get("paused"):
        return b["paused"]
    backstop = plan["run"].get("backstop") or {}
    reason = ""
    minutes = backstop.get("check_in_minutes")
    if minutes and b.get("since"):
        gone = minutes_since(b.get("last_check_in") or b["since"]) or 0
        if gone >= minutes:
            reason = f"{round(gone)} minutes since the run started or last checked in (check-ins every {minutes})"
    used, until = tokens_used(state), b.get("tokens_ok_until")
    if not reason and until and used >= until:
        reason = f"the agents have used {used:,} tokens (check-ins every {backstop.get('tokens'):,})"
    b["paused"] = reason
    return reason


def top_yields(plan: dict, state: dict, n: int = 5) -> str:
    y = yields(plan, state)
    parts = []
    for group, label in (("places", "places"), ("angles", "angles")):
        ranked = sorted(y[group].items(), key=lambda kv: (-kv[1]["yes"], kv[0]))[:n]
        if ranked:
            parts.append(f"best {label}: " + ", ".join(f"{k} ({v['yes']} yes of {v['decisions']})" for k, v in ranked))
    return "; ".join(parts) or "no decisions yet to judge by"


def search_area(run: Path) -> str:
    """The search's area as the config states it (business.serves), on one line; '' when it states none."""
    copy = run_config_file(run)
    try:
        cfg = parse_config(copy.read_text(encoding="utf-8"), copy.suffix.lower(), str(copy)) if copy else {}
    except (OSError, ValueError, SystemExit):
        return ""
    serves = one_line((cfg.get("business") or {}).get("serves"))
    return serves if len(serves) <= 400 else serves[:399].rstrip() + "…"


def unplanned_towns(run: Path, plan: dict, n: int = 12) -> str:
    """The towns the run's yes businesses are in that no slice names as a place, most businesses first, as
    "Town, ST (N)". An address that names no state is left out; a planned place that names a state matches that
    state only. Whether a town is inside the search area is the main chat's call: business.serves is free text."""
    def town_id(town):
        return re.sub(r"^saint ", "st ", town)
    planned = set()
    for s in plan.get("slices", []):
        for place in s.get("places", []):
            town, state = place_of(place)
            planned.add((town_id(town or norm(place)), state))
    found = {}
    for row in read_rows(run / "leads.csv") if (run / "leads.csv").is_file() else []:
        town, state = place_of(row.get("address", ""))
        if row.get("decision") != "yes" or not town or not state:
            continue
        if (town_id(town), state) in planned or (town_id(town), "") in planned:
            continue
        found.setdefault((town, state), set()).add(business_key(row))
    counts = {place: len(keys) for place, keys in found.items()}
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
    return "; ".join(f"{town.title()}{', ' + (state.upper() if len(state) == 2 else state.title()) if state else ''}"
                     f" ({count})" for (town, state), count in ranked)


MANAGER_QUIET_MINUTES = 15  # a manager that hasn't run `next --wave` for this long has probably ended


def manager_mode(plan: dict, state: dict) -> str:
    """Who runs this run's agent loop now: "main" (the main chat) or "agent" (a lead-manager agent)."""
    return state.get("manager_mode") or plan["run"].get("manager", "main")


def manager_launch(plan: dict, run: Path) -> dict:
    r = plan["run"]
    model, effort = r.get("manager_model", "sonnet"), r.get("manager_effort", "medium")
    return {"agent_type": "lead-manager", "model": model, "effort": effort,
            "description": f"lead-finder manager · {profile_name(model, effort)}",
            "prompt": f'You are the lead-finder manager for the run in "{run}". Run `python3 "{SCRIPT}" next "{run}" '
                      "--wave` and follow what it prints, exactly, until it tells you to report back."}


def active_path() -> Path:
    return home() / "active.json"


def mark_active(run: Path, status: str = "", summary=None, mode: str = "main") -> None:
    """Keeps active.json in step with the runs that have work out: the plugin's prompt hook reads it to remind the
    main chat of a run in progress. An ended run (or no status) is taken out. Never fails a command."""
    try:
        path = active_path()
        data = read_json(path) if path.is_file() else {}
        runs = data.get("runs", {}) if isinstance(data, dict) and isinstance(data.get("runs"), dict) else {}
        if not status or status in ("over", "complete"):
            runs.pop(str(run), None)
        else:
            runs[str(run)] = {"status": status, "working": (summary or {}).get("working", 0),
                              "queued": (summary or {}).get("queued", 0), "manager": mode, "updated": now()}
        if runs:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, {"runs": runs})
        elif path.is_file():
            path.unlink()
    except (OSError, ValueError, TypeError):
        pass


def cmd_manager(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    with editing(run) as state:
        mode = manager_mode(plan, state)
        seen = minutes_since(state.get("manager_seen") or "")
        if mode == "agent":
            state["manager_launched"] = now()
    if mode != "agent":
        print('This run\'s loop is run by the main chat (run.manager = "main"): keep using `next`. To hand it to a '
              f'lead-manager agent, run `scale "{run}" --manager agent` first.')
        return
    item = manager_launch(plan, run)
    if seen is not None and seen < MANAGER_QUIET_MINUTES:
        print(f"A manager ran `next --wave` {seen} min ago and is probably still running. Launch another only once "
              "its completion notice has come back.")
    print("Launch the manager now (Agent tool, run_in_background: true; subagent_type: lead-manager under its "
          "plugin's name, such as lead-finder:lead-manager, when your agent types list it, otherwise "
          "general-purpose):")
    print(f"- manager · agent {item['agent_type']} · model {item['model']} · effort {item['effort']} · description "
          f"\"{item['description']}\"")
    print(f"  prompt: {item['prompt']}")
    print("While it runs, answer the user and launch nothing yourself: it launches the agents in waves. When its "
          "notice comes back, act on what it reports (RUN COMPLETE, RUN OVER, PILOT DONE, CHECK IN, NEED SLICES, "
          "BLOCKED), then run `manager` again if the run goes on.")


def cmd_next(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    wave = bool(getattr(args, "wave", False))
    mode = manager_mode(plan, read_json(run / "state.json"))
    if mode == "agent" and not wave:
        print('This run\'s loop is run by its lead-manager agent (run.manager = "agent"), so `next` launches nothing '
              f'from the main chat. Use `tally` or `status` for numbers; run `manager "{run}"` to launch the manager '
              f'when none is running, or `scale "{run}" --manager main` to take the loop back.')
        return
    if mode != "agent" and wave:
        fail(f'--wave is for a lead-manager agent, and this run\'s loop is run by the main chat (run.manager = "main"). '
             f'Run `scale "{run}" --manager agent` first, or use `next` without --wave.')
    stuck_after = float(plan["run"]["stuck_minutes"])
    endless = bool(plan["run"].get("endless"))
    launches = []
    with editing(run) as state:
        if wave:
            state["manager_seen"] = now()
        over = stop_reason(plan, state)
        paced, pace_why = ("", "") if over else pace(state, run)
        check_in = "" if over else check_in_due(plan, state)
        active = [(k, a) for k, a in state["agents"].items() if a["status"] in ACTIVE]
        free = state["slots"] - len(active)
        browser_free = state["browser_slots"] - sum(1 for _, a in active if a["mode"] == "browser")
        waiting = [r for r in state["retries"] if r["status"] == "waiting"]
        if not over and not check_in:
            if state["browser"] != "off" and waiting:
                capacity = sum(max(0, (a["budget"]["fetches"] or NOMINAL_RETRY_READS) - a["fetches"])
                               for _, a in active if a["kind"] == "retry")
                uncovered = len(waiting) - capacity
                if uncovered >= int(plan["run"]["retry_min"]) or (uncovered > 0 and not state["queue"]):
                    per = max(1, plan["run"]["retry_budget"]["fetches"] or NOMINAL_RETRY_READS)
                    for _ in range(min(math.ceil(uncovered / per), free, browser_free)):
                        agent_id = f"R{state['next_retry']:02d}"
                        state["next_retry"] += 1
                        record = new_agent("retry", "", "browser", plan["run"]["retry_budget"], "launched")
                        record["launched"] = now()
                        state["agents"][agent_id] = record
                        launches.append(launch_line(agent_id, record, plan, run))
                        free -= 1
                        browser_free -= 1
            waiting_checks = sum(1 for c in state.get("checks", []) if c["status"] == "waiting")
            reads_per = check_reads_per(plan)
            if waiting_checks:
                uncovered = waiting_checks - sum(checks_left(a, reads_per) for _, a in active if a["kind"] == "check")
                per = max(1, checks_left(new_agent("check", "", "web", check_budget(plan), ""), reads_per))
                mode = "browser" if state["browser"] == "on" else "web"
                room = free if mode == "web" else min(free, browser_free)
                for _ in range(min(math.ceil(uncovered / per), room) if uncovered > 0 else 0):
                    agent_id = f"C{state.setdefault('next_check', 1):02d}"
                    state["next_check"] += 1
                    record = new_agent("check", "", mode, check_budget(plan), "launched")
                    record["launched"] = now()
                    state["agents"][agent_id] = record
                    launches.append(launch_line(agent_id, record, plan, run))
                    free -= 1
                    browser_free -= mode == "browser"
            waiting_expands = sum(1 for e in state.get("expands", []) if e["status"] == "waiting")
            if waiting_expands:
                uncovered = waiting_expands - sum(expands_left(a) for _, a in active if a["kind"] == "expand")
                if uncovered >= int(plan["run"]["retry_min"]) or (uncovered > 0 and not state["queue"]):
                    per = max(1, expands_left(new_agent("expand", "", "web", expand_budget(plan), "")))
                    mode = "browser" if state["browser"] == "on" else "web"
                    room = free if mode == "web" else min(free, browser_free)
                    for _ in range(max(0, min(math.ceil(uncovered / per), room))):
                        agent_id = f"E{state.setdefault('next_expand', 1):02d}"
                        state["next_expand"] += 1
                        record = new_agent("expand", "", mode, expand_budget(plan), "launched")
                        record["launched"] = now()
                        state["agents"][agent_id] = record
                        launches.append(launch_line(agent_id, record, plan, run))
                        free -= 1
                        browser_free -= mode == "browser"
            keep = []
            for agent_id in state["queue"]:
                record = state["agents"][agent_id]
                if record["status"] != "queued":
                    continue
                if free <= 0 or (record["mode"] == "browser" and browser_free <= 0):
                    keep.append(agent_id)
                    continue
                record["status"], record["launched"] = "launched", now()
                launches.append(launch_line(agent_id, record, plan, run))
                free -= 1
                browser_free -= record["mode"] == "browser"
            state["queue"] = keep
            if launches and state.get("backstop") and not state["backstop"].get("since"):
                state["backstop"]["since"] = now()
        working = [k for k, a in state["agents"].items() if a["status"] in ACTIVE]
        quiet = [(k, quiet_minutes(a)) for k, a in state["agents"].items()
                 if a["status"] in ACTIVE and (quiet_minutes(a) or 0) >= stuck_after
                 and k not in [x["agent"] for x in launches]]
        unrecorded = [k for k, a in state["agents"].items() if a["status"] == "done" and a.get("tokens") is None]
        need_slices = (endless and not over and not check_in and not state["queue"] and not state["held"]
                       and free > 0)
        summary = {
            "working": len(working), "slots": state["slots"], "browser_slots": state["browser_slots"],
            "slots_auto": bool(state.get("slots_auto")), "queued": len(state["queue"]), "held": len(state["held"]),
            "retries_waiting": sum(1 for r in state["retries"] if r["status"] == "waiting"),
            "checks_waiting": sum(1 for c in state.get("checks", []) if c["status"] == "waiting"),
            "expands_waiting": sum(1 for e in state.get("expands", []) if e["status"] == "waiting"),
            "browser": state["browser"], "free": max(0, free), "yes": len(state["yes_keys"]),
            "tokens": tokens_used(state), "usage_missing": unrecorded,
        }

    if launches or working:
        status = "stopping" if over else ("check_in" if check_in else "running")
    elif over:
        status = "over"
    elif check_in:
        status = "check_in"
    elif summary["held"]:
        status = "pilot_done"
    elif need_slices:
        status = "need_slices"
    elif summary["queued"] or summary["expands_waiting"] or summary["checks_waiting"]:
        status = "blocked"
    else:
        status = "complete"
    mark_active(run, status, summary, mode)
    if args.json:
        print(json.dumps({"status": status, "reason": over or check_in,
                          "scaled": pace_why if paced == "SCALED" else "",
                          "limited": pace_why if paced == "LIMITED" else "", "need_slices": need_slices,
                          "launch": launches, "quiet": quiet, **summary}, indent=2))
        sys.exit(EXIT_STOP if status in ("over", "pilot_done", "complete") else 0)

    if paced:
        print(f"{paced}: {pace_why}.")
    if launches:
        if wave:
            print(f"Wave: launch {len(launches)} now, all in ONE message (Agent tool, run_in_background: false, so "
                  "each one's result comes back to you; subagent_type: the agent named below under its plugin's name, "
                  "such as lead-finder:lead-searcher, when your agent types list it, otherwise general-purpose). When "
                  "every one has returned, run this same `next --wave` command again. Report back to the main chat "
                  "when it prints RUN COMPLETE, RUN OVER, PILOT DONE, CHECK IN, NEED SLICES or BLOCKED.")
        else:
            print(f"Launch {len(launches)} now, all in one message (Agent tool, run_in_background: true; "
                  "subagent_type: the agent named below under its plugin's name, such as lead-finder:lead-searcher, "
                  "when your agent types list it, otherwise general-purpose):")
        for item in launches:
            print(f"- {item['agent']} · {item['kind']} · {item['mode']} · agent {item['agent_type']} · model "
                  f"{item['model']} · effort {item['effort']} · description \"{item['description']}\"")
            print(f"  prompt: {item['prompt']}")
        print()
    elif status in ("running", "stopping") and wave:
        print(f"Nothing to launch while {summary['working']} agents are marked working. If every agent of your last "
              "wave has returned, run `status`, `requeue` each one it still shows as working, then `next --wave` "
              "again. If agents of yours are still running, wait for them.")
    elif status in ("running", "stopping"):
        print("Nothing to launch: wait for the next completion notice.")
    slots_text = f"{summary['slots']} slots" + (' (slots "*")' if summary["slots_auto"] else "")
    print(f"{summary['working']} of {slots_text} working · {summary['queued']} slices queued"
          + (f" · {summary['held']} held" if summary["held"] else "")
          + (f" · {summary['retries_waiting']} pages waiting for a browser agent" if summary["retries_waiting"] else "")
          + (f" · {summary['checks_waiting']} businesses waiting to be checked" if summary["checks_waiting"]
             else "")
          + (f" · {summary['expands_waiting']} yes businesses waiting for their other locations to be followed"
             if summary["expands_waiting"] else ""))
    if unrecorded:
        print("Usage not recorded yet: " + ", ".join(unrecorded) + ". For each one whose completion notice "
              "you have, pass the notice's numbers to `usage`.")
    if quiet:
        print("Quiet for a while: " + ", ".join(f"{k} ({m} min)" for k, m in quiet)
              + ". If one stays quiet, stop it with TaskStop, then run `requeue` for it.")
    if status == "stopping":
        print(f"Stopping: {over}. Wait for the working agents' notices, and record the usage of any `next` lists as not recorded.")
    elif status == "over":
        print(f"RUN OVER: {over}. Run finalize.")
    elif status == "check_in":
        print(f"CHECK IN: {check_in}. {summary['yes']} unique yes leads and {summary['tokens']} agent tokens so far; "
              f"{summary['working']} agents still working, and nothing new launches. Ask the user whether to keep "
              f'going. On yes, run `resume`; on stop, run `halt`.')
    elif status == "pilot_done":
        print(f"PILOT DONE: {summary['held']} slices are held. Show the user the tally and some leads; on their go, "
              "run `scale` to release the rest, or finalize.")
    elif status == "blocked":
        print("BLOCKED: work is waiting (slices, or businesses to check or expand) but no slot can take it "
              "(browser slots are 0?). Change it with `scale`.")
    elif status == "complete":
        extra = ""
        if summary["retries_waiting"] and summary["browser"] == "off":
            extra = f" {summary['retries_waiting']} refused pages were never re-read: the browser is off."
        done_text = "every earlier business is checked" if plan.get("check_run") else "every slice is done"
        print(f"RUN COMPLETE: {done_text}.{extra} Run finalize.")
    if need_slices:
        how = ("new_slices = \"ask\": show the user the batch you propose and wait for their go"
               if plan["run"].get("new_slices", "ask") == "ask" else
               "new_slices = \"go\": add it now and tell the user in one line")
        area, towns = search_area(run), unplanned_towns(run, plan)
        print(f"NEED SLICES: every slice in the plan has launched and {summary['free']} slots are free (agents = \"*\"). "
              + (f'The search area (business.serves): "{area}". Every place in the batch stays inside it; a place '
                 "outside it is not a slice (expand follows a yes business's locations past the area). "
                 if area else "The config states no area (business.serves): keep the batch near the planned places. ")
              + (f"First candidates: towns with yes businesses that no slice planned (yes businesses in each): "
                 f"{towns}. Check each against the area and leave out any outside it. " if towns else "")
              + f"Then propose from what produced leads ({top_yields(plan, read_json(run / 'state.json'))}): "
              "nearby places, related angles, more list pages. Add it with "
              f'`extend "{run}" --places "A; B" --angles "x; y"`. {how}.')
    if status in ("over", "pilot_done", "complete"):
        sys.exit(EXIT_STOP)


def parse_slots(value: str, what: str):
    """A --slots value: a whole number, or "*" (None) to let the run scale it."""
    if value is None:
        return False, None
    if is_star(value):
        return True, None
    try:
        return True, max(0, int(value))
    except ValueError:
        fail(f'{what} must be a whole number or "*", not {value!r}')


def cmd_scale(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    slots_given, slots = parse_slots(args.slots, "--slots")
    browser_given, browser_slots = parse_slots(args.browser_slots, "--browser-slots")
    with editing(run) as state:
        released = []
        if args.slices or not (slots_given or browser_given or args.browser or getattr(args, "manager", None)):
            count = len(state["held"]) if (args.slices or "all") == "all" else int(args.slices)
            released, state["held"] = state["held"][:count], state["held"][count:]
            for agent_id in released:
                state["agents"][agent_id]["status"] = "queued"
            state["queue"] += released
        if slots_given:
            state["slots_auto"] = slots is None
            state["slots"] = min(state["slots"], SLOT_CAP) if slots is None else max(1, slots)
        if browser_given:
            state["browser_slots_auto"] = browser_slots is None
            state["browser_slots_set"] = browser_slots
            if browser_slots is not None:
                state["browser_slots"] = browser_slots
        if slots_given or browser_given:
            sync_browser_slots(state)
        if getattr(args, "manager", None):
            state["manager_mode"] = args.manager
        if args.browser:
            state["browser"] = args.browser
            for agent_id in state["queue"] + state["held"]:
                record = state["agents"][agent_id]
                if record["kind"] == "slice" and not slice_of(plan, record["slice"]).get("mode_set"):
                    record["mode"] = "browser" if args.browser == "on" else "web"
        summary = (len(state["queue"]), len(state["held"]), state["slots"], state["browser_slots"], state["browser"],
                   ' "*"' if state.get("slots_auto") else "", ' "*"' if state.get("browser_slots_auto") else "")
    mode = manager_mode(plan, read_json(run / "state.json"))
    print(f"released {len(released)} slices · {summary[0]} queued · {summary[1]} held · {summary[2]} slots{summary[5]} "
          f"({summary[3]} browser{summary[6]}) · browser {summary[4]} · loop run by "
          + ("a lead-manager agent. Run `manager` to launch it." if mode == "agent" else "the main chat. Run `next` to launch."))


def split_list(values) -> list:
    out = []
    for value in values or []:
        out += [one_line(v) for v in str(value).split(";") if one_line(v)]
    return out


def cmd_extend(args) -> None:
    run = run_folder(args.run)
    places, angles, seeds = split_list(args.places), split_list(args.angles), split_list(args.seed)
    if not places and not angles:
        fail("give --places, --angles or both")
    if args.model or args.effort:
        problems = check_profile(args.model or "haiku", args.effort or "low", "extend")
        if problems:
            fail("; ".join(problems))
    with editing(run) as state:
        plan = load_plan(run)
        r = plan["run"]
        if plan.get("check_run"):
            fail("a check rerun has no slices to add to: it re-reads the earlier businesses it was given")
        if "budget" not in r:
            fail("this run folder was made by an older leadbook; start a new run with --prior to extend it")
        existing = {(p, a) for s in plan["slices"] for p in (s["places"] or [""]) for a in (s["angles"] or [""])}
        cells = cut_cells(places, angles, args.split or "grid")
        fresh = [c for c in cells
                 if not all((p, a) in existing for p in (c[0] or [""]) for a in (c[1] or [""]))]
        start = max((int(re.sub(r"\D", "", s["id"].split("-")[0]) or 0) for s in plan["slices"]), default=0) + 1
        added = []
        for i, (cell_places, cell_angles) in enumerate(fresh):
            s = new_slice(f"A{start + i:02d}", {**r, "browser": state["browser"]}, list(cell_places),
                          list(cell_angles), seeds[i::len(fresh)])
            if args.model or args.effort:
                s["model"], s["effort"] = args.model or r["model"], args.effort or r["effort"]
                s["profile_set"] = True
            added.append(s)
        assign_profiles(added, r, r.setdefault("mix_counts", []))
        plan["slices"] += added
        note_overlaps(plan["slices"])
        write_json(run / "plan.json", plan)
        for s in added:
            state["agents"][s["id"]] = new_agent("slice", s["id"], s["mode"], s["budget"], "queued")
            state["queue"].append(s["id"])
    if not added:
        print("nothing added: every place and angle given is already in the plan.")
        return
    ids = added[0]["id"] if len(added) == 1 else f"{added[0]['id']} to {added[-1]['id']}"
    skipped = len(cells) - len(fresh)
    print(f"added {len(added)} slice{'s' if len(added) != 1 else ''} ({ids})"
          + (f"; {skipped} already in the plan" if skipped else "") + ". Run `next` to launch.")
    for s in added:
        print(f"- {s['id']} · {slice_profile(s, plan)} · {'; '.join(s['places']) or 'any'} · "
              f"{'; '.join(s['angles']) or 'any'}")


def cmd_resume(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    backstop = plan["run"].get("backstop") or {}
    with editing(run) as state:
        b = state.setdefault("backstop", {"since": now(), "last_check_in": None, "tokens_ok_until": None,
                                          "paused": ""})
        b["paused"], b["last_check_in"] = "", now()
        if backstop.get("tokens"):
            b["tokens_ok_until"] = tokens_used(state) + backstop["tokens"]
        until = b.get("tokens_ok_until")
    parts = []
    if backstop.get("check_in_minutes"):
        parts.append(f"in {backstop['check_in_minutes']} minutes")
    if until:
        parts.append(f"at {until} agent tokens")
    print("resumed. Next check-in " + (" or ".join(parts) if parts else "never: the backstop is off")
          + ". Run `next` to launch.")


def cmd_requeue(args) -> None:
    run = run_folder(args.run)
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        if record["status"] in ("queued", "held"):
            message = f"{agent_id} is already waiting ({record['status']})."
        elif record["status"] == "launched" and not record.get("started"):
            record["status"], record["launched"] = "queued", None
            state["queue"].insert(0, agent_id)
            message = f"{agent_id} is back at the front of the queue; `next` lists it again when a slot frees."
        else:
            release_claim(state, agent_id, record)
            if record["status"] in ACTIVE:
                record["status"] = "replaced"
                record["finished"] = now()
                record["note"] = one_line(args.reason or "stopped by the main chat")[:500]
            b = record["budget"]
            used = {"searches": record["searches"], "fetches": record["fetches"], "max_leads": record["yes"]}
            rest = {k: (None if b[k] is None else max(0, int(b[k]) - used[k])) for k in used}
            if record["kind"] == "retry":
                message = f"{agent_id} is stopped and its page is back in the queue; `next` launches a new retry agent."
            elif record["kind"] in ("check", "expand"):
                message = (f"{agent_id} is stopped; `next` launches new {record['kind']} agents for the businesses "
                           "still waiting.")
            elif rest["fetches"] == 0 or rest["max_leads"] == 0:
                message = f"{agent_id} is stopped; its slice had no budget left, so nothing is queued."
            else:
                base = record["slice"]
                n = 2
                while f"{base}-{n}" in state["agents"]:
                    n += 1
                new_id = f"{base}-{n}"
                state["agents"][new_id] = new_agent("slice", base, record["mode"], rest, "queued")
                state["queue"].insert(0, new_id)
                state["agents"][new_id]["model"], state["agents"][new_id]["effort"] = record["model"], record["effort"]
                message = (f"{agent_id} is stopped. {new_id} takes the rest of slice {base} "
                           f"({limit_text(rest['searches'])} searches, {limit_text(rest['fetches'])} fetches) "
                           "at the front of the queue; `next` lists it.")
    print(message)


def cmd_tally(args) -> None:
    m = compute_metrics(run_folder(args.run))
    print(json.dumps(m, indent=2) if args.json else tally_text(m))


def cmd_status(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    state = read_json(run / "state.json")
    stuck_after = float(plan["run"]["stuck_minutes"])
    print("| Agent | Kind | Mode | Model | State | Searches | Fetches | Yes | No | Tokens | Note |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for agent_id, u in state["agents"].items():
        if u["status"] in ("queued", "held") and not args.all:
            continue
        b = u["budget"]
        where = u["status"]
        quiet = quiet_minutes(u)
        if u["status"] in ACTIVE and quiet is not None and quiet >= stuck_after:
            where += f", quiet {quiet} min"
        note = u["note"] or (f"reading {u['claimed']}" if u.get("claimed") else
                             (f"checking {u['check_key'].split(':', 1)[-1]}" if u.get("check_key") else
                              (f"following {u['expand_key'].split(':', 1)[-1]}" if u.get("expand_key") else "")))
        print(f"| {agent_id} | {u['kind']} | {u['mode']} | {agent_profile(u, plan)} | {where} | "
              f"{u['searches']}/{limit_text(b['searches'])} | {u['fetches']}/{limit_text(b['fetches'])} | "
              f"{u['yes']} | {u['no']} | {u['tokens'] or '-'} | {cell(note)} |")
    print(f"\nQueued: {len(state['queue'])} · held: {len(state['held'])}"
          + ("" if args.all else " (add --all to list them)"))


def cmd_show(args) -> None:
    run = run_folder(args.run)
    final = run / "leads-final.csv"
    path = run / "leads.csv" if args.raw or not final.is_file() else final
    rows = read_rows(path)
    if args.yes:
        rows = [r for r in rows if r.get("decision") == "yes"]
    columns = ["name", "website", "email", "phone", "decision", "confidence"]
    columns += ["times_found", "method", "found_by"] if path == final else ["method", "tools", "agent"]
    columns += ["reason"]
    print(f"{path} · {len(rows)} rows" + (" (yes only)" if args.yes else ""))
    print()
    print("| " + " | ".join(columns) + " |")
    print("| " + " | ".join("---" for _ in columns) + " |")
    for r in rows[: args.limit]:
        print("| " + " | ".join(cell(r.get(c, ""))[:200 if c == "reason" else None] for c in columns) + " |")
    if len(rows) > args.limit:
        print(f"\n... and {len(rows) - args.limit} more rows in the file.")


TOKEN_KINDS = ("input", "cache_write", "cache_read", "output")  # `usage` flags --input, --cache-write, ...


def cmd_usage(args) -> None:
    run = run_folder(args.run)
    with editing(run) as state:
        agent_id, record = agent_record(state, args.agent)
        record["tokens"] = args.tokens
        record["usage_by"] = args.by
        if args.tool_uses is not None:
            record["tool_uses"] = args.tool_uses
        if args.duration_ms is not None:
            record["duration_ms"] = args.duration_ms
        kinds = {k: getattr(args, k) for k in TOKEN_KINDS if getattr(args, k) is not None}
        if kinds:  # what it spent over all its requests, by kind: the dashboard prices them
            record["token_kinds"] = kinds
        release_claim(state, agent_id, record)
        activate(state, agent_id, record)
        if record["status"] not in ENDED:
            record["status"] = "done"
        record["finished"] = record.get("finished") or now()
    print(f"usage recorded for {agent_id}: {args.tokens} tokens. Its slot is free: run `next` if you have not "
          "since its notice.")


def cmd_halt(args) -> None:
    run = run_folder(args.run)
    with editing(run) as state:
        state["halted"] = {"at": now(), "reason": one_line(args.reason or "")}
        working = [k for k, a in state["agents"].items() if a["status"] in ACTIVE]
    print(f"halted: every agent stops at its next step, and `next` launches nothing more. "
          f"Still working: {', '.join(working) or 'none'}. Agents in the middle of one search or fetch finish it first.")


SAME = {  # how two values of a column are compared before they count as a conflict
    "name": name_key,
    "website": site_key,
    "email": lambda v: v.strip().lower(),
    "phone": lambda v: re.sub(r"\D", "", v)[-10:],
    "address": address_key,
    "locations": lambda v: re.sub(r"\D", "", v) or norm(v),
    "locations_total": lambda v: re.sub(r"\D", "", v),
    "contact_page": url_key,
    "contact_form": url_key,
    "request_form": url_key,
}
OTHER_CONTACTS = ("email", "phone", "contact_name", "contact_title")  # more than one goes to other_contacts


def union(rows: list, column: str) -> str:
    out = []
    for r in rows:
        for part in (r.get(column) or "").split(";"):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return "; ".join(out)


def merge_group(key: str, rows: list, extra: list, resolved: dict, keys: int = 1) -> tuple:
    """One business (or location) from its rows, plus every field the rows disagree on. Each field takes the first
    value found, most confident agreeing row first. keys 2: a second email, phone or contact is not a conflict but
    another contact for the same place, kept in other_contacts."""
    yes = [r for r in rows if r["decision"] == "yes"]
    no = [r for r in rows if r["decision"] == "no"]
    if resolved.get("decision") in ("yes", "no"):
        final = resolved["decision"]
    elif yes and no:  # agents disagree: the most confident one decides; a tie goes to no
        final = max(rows, key=lambda r: (int(r["confidence"] or 0), r["decision"] == "no"))["decision"]
    else:
        final = "yes" if yes else "no"
    agreeing = sorted([r for r in rows if r["decision"] == final], key=lambda r: -int(r["confidence"] or 0))
    others = sorted([r for r in rows if r["decision"] != final], key=lambda r: -int(r["confidence"] or 0))
    ordered = agreeing + others

    merged, conflicts = {}, []
    for column in [c for c in LEAD_COLUMNS if c != "other_contacts"] + extra:
        same = SAME.get(column, norm)
        values = {}
        for r in ordered:
            if r.get(column):
                values.setdefault(same(r[column]) or r[column], []).append(r)
        # a value settled with `resolve` wins, even an empty one: "" clears the field
        chosen = resolved[column] if column in resolved else next((r[column] for r in ordered if r.get(column)), "")
        if column == "website" and column not in resolved and key.startswith("site:"):
            own = key.split("|", 1)[0][len("site:"):]  # a row merged in from a listing shows the business's own site
            chosen = next((r[column] for r in ordered if site_key(r.get(column, "")) == own), chosen)
        merged[column] = chosen
        if len(values) > 1 and not (keys >= 2 and column in OTHER_CONTACTS):
            conflicts.append({
                "key": key, "name": ordered[0]["name"], "field": column, "chosen": chosen,
                "values": "; ".join(f"{group[0][column]} ({', '.join(sorted({g['agent'] for g in group}))})"
                                    for group in values.values()),
                "settled": "yes" if column in resolved else "no",
            })
    if yes and no:
        conflicts.append({"key": key, "name": ordered[0]["name"], "field": "decision", "chosen": final,
                          "values": f"yes ({', '.join(sorted({r['agent'] for r in yes}))}); "
                                    f"no ({', '.join(sorted({r['agent'] for r in no}))})",
                          "settled": "yes" if "decision" in resolved else "no"})
    if "other_contacts" in resolved:  # a value the user settled with `resolve` replaces the merged one
        merged["other_contacts"] = resolved["other_contacts"]
    else:
        merged["other_contacts"] = other_contacts(merged, ordered) if keys >= 2 else union(ordered, "other_contacts")
    merged["decision"] = final
    merged["confidence"] = str(round(sum(int(r["confidence"] or 0) for r in agreeing) / len(agreeing))) if agreeing else ""
    merged["times_found"] = str(len(rows))
    merged["votes"] = f"yes {len(yes)} / no {len(no)}"
    merged["conflicts"] = "; ".join(c["field"] for c in conflicts if c["settled"] == "no")
    merged["reason"] = (agreeing or ordered)[0]["reason"]
    if resolved.get("confidence"):  # `merge` settles these with a newer run's decision
        merged["confidence"] = resolved["confidence"]
    if "reason" in resolved:
        merged["reason"] = resolved["reason"]
    urls = []
    for r in ordered:
        urls += [u for u in r["sources"].split() if u not in urls]
    merged["sources"] = " ".join(urls)
    merged["method"] = union(ordered, "method")
    merged["tools"] = union(ordered, "tools")
    merged["found_by"] = ", ".join(sorted({r["agent"] for r in rows}))
    merged["checked_at"] = min(r["checked_at"] for r in rows)
    return merged, conflicts


def other_contacts(merged: dict, rows: list) -> str:
    """The emails, phones and contact names of one place beyond the ones chosen, with what agents listed there."""
    out, seen = [], set()

    def keep(label, value):
        if value and label not in seen:
            seen.add(label)
            out.append(value)

    for column in ("email", "phone"):
        seen.add(f"{column}:{SAME[column](merged[column])}" if merged.get(column) else "")
        for r in rows:
            if r.get(column):
                keep(f"{column}:{SAME[column](r[column])}", one_line(r[column]))
    seen.add(f"contact:{name_key(merged.get('contact_name', ''))}" if merged.get("contact_name") else "")
    for r in rows:
        if r.get("contact_name"):
            title = one_line(r.get("contact_title"))
            keep(f"contact:{name_key(r['contact_name'])}", one_line(r["contact_name"]) + (f" ({title})" if title else ""))
    for r in rows:
        for part in (r.get("other_contacts") or "").split(";"):
            keep(f"listed:{norm(part)}", part.strip())
    return "; ".join(out)


def known_matches(known: list, rows: list) -> dict:
    """For each known answer, the final decision on it, or '' if never checked."""
    by_key = {}
    for r in rows:
        by_key.setdefault(lead_key(r), r)
        by_key.setdefault(f"name:{name_key(r['name'])}", r)
    out = {}
    for answer in known:
        hit = by_key.get(entry_key(answer)) or by_key.get(f"name:{name_key(answer)}")
        out[answer] = hit["decision"] if hit else ""
    return out


def timeline_rows(run: Path) -> list:
    """Running totals by minute: searches, fetches, refusals, decisions, yes."""
    actions = read_rows(run / "actions.csv")
    times = [parse_time(a["time"]) for a in actions]
    if not any(times):
        return []
    start = min(t for t in times if t)
    buckets = {}
    for a, t in zip(actions, times):
        if not t:
            continue
        minute = int((t - start).total_seconds() // 60)
        b = buckets.setdefault(minute, {"searches": 0, "fetches": 0, "refused": 0, "decisions": 0, "yes": 0})
        if a["kind"] == "search":
            b["searches"] += 1
        elif a["kind"] == "fetch":
            b["fetches"] += 1
            b["refused"] += a["outcome"] in REFUSED
        elif a["kind"] == "decision":
            b["decisions"] += 1
            b["yes"] += a["outcome"] == "yes"
    out, total = [], {"searches": 0, "fetches": 0, "refused": 0, "decisions": 0, "yes": 0}
    for minute in range(max(buckets) + 1):
        for k, v in buckets.get(minute, {}).items():
            total[k] += v
        out.append({"minute": minute, **{f"total_{k}": v for k, v in total.items()}})
    return out


CHANGE_COLUMNS = ["change", "name", "website", "before_decision", "before_level", "after_decision", "after_level",
                  "new_details", "reason", "from_run", "key"]


def change_rows(checks: list, by_key: dict) -> list:
    """For a check rerun: each earlier business, its decision before and after, and the details that are new.
    One the agents could not read again keeps its earlier decision and is marked unchecked."""
    out = []
    for c in checks:
        before, after = c["before"], by_key.get(c["key"])
        row = {"name": c["name"], "website": c["website"], "before_decision": before["decision"],
               "before_level": before["confidence"], "after_decision": "", "after_level": "", "new_details": "",
               "reason": "not read again: the earlier decision stands", "from_run": c["from_run"], "key": c["key"]}
        if not after:
            row["change"] = "unchecked"
            out.append(row)
            continue
        row.update(name=after.get("name") or c["name"], website=after.get("website") or c["website"],
                   after_decision=after["decision"], after_level=after["confidence"], reason=after["reason"])
        if not before["decision"]:
            row["change"] = f"decided {after['decision']}"
        elif after["decision"] != before["decision"]:
            row["change"] = f"{before['decision']} to {after['decision']}"
        else:
            row["change"] = f"same: {after['decision']}"
        details = []
        for field in CHANGE_FIELDS:
            old, new = before.get(field, ""), one_line(after.get(field))
            same = SAME.get(field, norm)
            if new and (not old or (same(old) or old) != (same(new) or new)):
                details.append(f"{field}: {old} → {new}" if old else f"{field}: {new} (new)")
        row["new_details"] = "; ".join(details)
        out.append(row)
    rank = {"no to yes": 0, "yes to no": 1}
    out.sort(key=lambda r: (rank.get(r["change"], 4 if r["change"] == "unchecked" else (2 if r["new_details"] else 3)),
                            r["name"].lower()))
    return out


def change_summary(changes: list) -> list:
    count = lambda label: sum(1 for c in changes if c["change"] == label)
    checked = [c for c in changes if c["change"] != "unchecked"]
    same = [c for c in checked if c["change"].startswith("same")]
    lines = ["## What the check changed", "",
             f"- Checked again: {len(checked)} of {len(changes)} earlier businesses. No to yes: {count('no to yes')}. "
             f"Yes to no: {count('yes to no')}. Same decision: {len(same)}"
             f" ({sum(1 for c in same if c['new_details'])} with new details).",
             f"- Unchecked: {count('unchecked')}. The agents could not read them again, so their earlier decisions "
             "stand.", ""]
    shown = [c for c in checked if not c["change"].startswith("same") or c["new_details"]]
    if shown:
        lines += ["| Change | Business | Before | After | New details | Why now |", "| --- | --- | --- | --- | --- | --- |"]
        for c in shown[:40]:
            lines.append(f"| {c['change']} | {cell(c['name'])} | {c['before_decision']} {c['before_level']} | "
                         f"{c['after_decision']} {c['after_level']} | {cell(c['new_details']) or '-'} | "
                         f"{cell(c['reason'])[:200]} |")
        if len(shown) > 40:
            lines.append(f"\n... and {len(shown) - 40} more in `changes.csv`.")
        lines.append("")
    return lines


def final_columns(plan: dict) -> list:
    return LEAD_COLUMNS + plan["extra_columns"] + FINAL_TAIL + KEY_COLUMNS


def cmd_finalize(args) -> None:
    run = run_folder(args.run)
    mark_active(run)
    lines = finalize_run(run, args.sample)
    print("\n".join(lines))
    combined = combine_after(run)
    if combined:
        print()
        print("\n".join(combined))
    print(f"\nRun folder: {run}")
    print(f"The files to keep (the config, the dashboard, the workbook and leads-final.csv) are listed in "
          f"{run / 'README.md'}")


def final_rows(run: Path, plan: dict, state: dict, rows: list) -> tuple:
    """A run's rows merged the way finalize writes them, written nowhere: (the final rows, the conflicts, each final
    row by its group key)."""
    extra = plan["extra_columns"]
    keys = plan.get("keys", 1)
    groups = run_groups(run, plan, rows)
    resolutions = read_json(run / "resolutions.json") if (run / "resolutions.json").exists() else {}
    filled = read_json(run / "backfill.json") if (run / "backfill.json").exists() else {}
    prior = state.get("prior", {})
    the_run, the_config = run_id_of(run, plan), config_id_of(run, plan)
    final, conflicts, by_key = [], [], {}
    for key, group in groups.items():
        merged, found = merge_group(key, group, extra, resolutions.get(key, {}), keys)
        for field, value in filled.get(key, {}).items():  # what `backfill` found in the logs fills blanks only
            if not merged.get(field):
                merged[field] = value
        merged["found_before"] = prior.get(key) or prior.get(plan_key(plan, group[0]), "")
        merged["business_key"], own_location = keyed_business(key, merged)
        merged["location_key"] = (key if keys >= 2 and plan["one_row_per"] == "location" and not plan.get("check_run")
                                  and SPLIT_MARK not in key else own_location)
        vias = [r.get("found_via") for r in group if r.get("found_via")]
        merged["found_via"] = "search" if "search" in vias or not vias else vias[0]
        merged["location_of"] = (next((r["location_of"] for r in group if r.get("location_of")), "")
                                 if merged["found_via"] == "expand" else "")
        merged["run_id"], merged["config_id"] = the_run, the_config
        final.append(merged)
        by_key[key] = merged
        conflicts += found
    final.sort(key=lambda r: (r["decision"] != "yes", -int(r["confidence"] or 0), r["name"].lower()))
    return final, conflicts, by_key


def finalize_run(run: Path, sample=None) -> list:
    """Merge the decisions into the final files and the summary; returns the summary's lines."""
    plan = load_plan(run)
    state = read_json(run / "state.json")
    extra = plan["extra_columns"]
    final, conflicts, by_key = final_rows(run, plan, state, read_rows(run / "leads.csv"))
    write_rows(run / "leads-final.csv", final_columns(plan), final)
    write_rows(run / "conflicts.csv", ["key", "name", "field", "chosen", "values", "settled"], conflicts)
    write_rows(run / "retries.csv", RETRY_COLUMNS, state["retries"])
    open_conflicts = [c for c in conflicts if c["settled"] == "no"]
    changes = change_rows(state.get("checks", []), by_key) if plan.get("check_run") else []
    if plan.get("check_run"):
        write_rows(run / "changes.csv", CHANGE_COLUMNS, changes)

    yes = [r for r in final if r["decision"] == "yes"]
    size = sample if sample is not None else plan["check"]["rate_sample"]
    rate_path = run / "rate-me.csv"
    kept_ratings = any((r.get("user_says") or "").strip() for r in read_rows(rate_path)) if rate_path.is_file() else False
    if not kept_ratings:
        sample = rating_sample(final, size, random.Random(plan["name"]))
        write_rows(rate_path, RATE_COLUMNS[:-2] + extra + RATE_COLUMNS[-2:],
                   [{**r, "n": i, "user_says": "", "why": ""} for i, r in enumerate(sample, 1)])

    m = compute_metrics(run)
    write_rows(run / "metrics.csv", ["group", "metric", "value", "unit"], metric_rows(m))
    agent_rows = []
    for agent_id, u in state["agents"].items():
        s = slice_of(plan, u["slice"])
        agent_rows.append({"agent": agent_id, "kind": u["kind"], "mode": u["mode"],
                           "model": agent_profile(u, plan).split("/")[0], "effort": agent_profile(u, plan).split("/")[1],
                           "status": u["status"],
                           "places": "; ".join(s.get("places", [])), "angles": "; ".join(s.get("angles", [])),
                           "searches": u["searches"], "fetches": u["fetches"], "yes": u["yes"], "no": u["no"],
                           "tokens": u["tokens"] or "", "duration_ms": u["duration_ms"] or "",
                           "started": u["started"] or "", "finished": u["finished"] or "", "note": u["note"]})
    write_rows(run / "agents.csv", list(agent_rows[0]) if agent_rows else ["agent"], agent_rows)
    timeline = timeline_rows(run)
    write_rows(run / "timeline.csv", list(timeline[0]) if timeline else ["minute"], timeline)

    lines = [f"# Lead-finder run: {plan['name']}", "", tally_text(m), ""]  # the tally names the config and run IDs
    if state["queue"] or state["held"]:
        lines += [f"Not run: {len(state['queue'])} queued and {len(state['held'])} held slices. "
                  "`scale` and `next` can still run them into this folder.", ""]
    if open_conflicts:
        lines += [f"## Conflicts to settle ({len(open_conflicts)})", "",
                  "Agents recorded different values for the same business. The chosen value is in the "
                  "final file until the user picks; settle one with `resolve`, then run `finalize` again.", "",
                  "| Business | Field | Chosen for now | Values found (by agent) | Key |",
                  "| --- | --- | --- | --- | --- |"]
        for c in open_conflicts[:40]:
            lines.append(f"| {cell(c['name'])} | {c['field']} | {cell(c['chosen'])} | {cell(c['values'])} | `{c['key']}` |")
        if len(open_conflicts) > 40:
            lines.append(f"\n... and {len(open_conflicts) - 40} more in `conflicts.csv`.")
        lines.append("")
    else:
        lines += ["No open conflicts: where agents found the same business, they agreed.", ""]
    if plan.get("check_run"):
        lines += change_summary(changes)
    known = plan["check"]["known_answers"]
    if known:
        example_keys = {entry_key(e) for e in plan["check"]["example_leads"]}
        held_out = [k for k in known if entry_key(k) not in example_keys]
        result = known_matches(held_out, final)
        found = [k for k, d in result.items() if d == "yes"]
        said_no = [k for k, d in result.items() if d == "no"]
        missed = [k for k, d in result.items() if not d]
        lines += ["## Against the known answers", "",
                  f"- Found and said yes: {len(found)} of {len(held_out)} ({pct(len(found), len(held_out))}%)",
                  f"- Found but said no: {len(said_no)}" + (f" ({'; '.join(said_no)})" if said_no else ""),
                  f"- Never found: {len(missed)}" + (f" ({'; '.join(missed)})" if missed else "")]
        if len(held_out) < len(known):
            lines.append(f"- Left out of the score because they are also example leads: {len(known) - len(held_out)}")
        lines.append("")
    lines += ["## Top yes leads", "",
              "| Name | Website | Email | Contact page | Request form | Confidence | Votes | Method | Reason |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in yes[:15]:
        lines.append(f"| {cell(r['name'])} | {cell(r['website'])} | {cell(r['email'])} | "
                     f"{cell(r.get('contact_page')) or '-'} | {cell(r.get('request_form')) or '-'} | {r['confidence']} | "
                     f"{r['votes']} | {cell(r['method'])} | {cell(r['reason'])} |")
    lines += ["", "## Files", "",
              f"- `leads-final.csv`: one row per {plan['one_row_per']}, yes first, most confident first; "
              "business_key and location_key say which business and location each row is, run_id and config_id "
              "which run and config made it",
              "- `conflicts.csv`: every field agents disagreed on, settled or not",
              "- `leads.csv`: every decision as the agents recorded it, never rewritten",
              "- `metrics.csv`, `agents.csv`, `timeline.csv`, `retries.csv`: the numbers behind the tally",
              "- `rate-me.csv`: a mix of yes and no decisions across the confidence levels, to rate with `rate`, "
              "then `score` and `learn`" + (" (kept: it already holds ratings)" if kept_ratings else ""),
              "- `actions.csv`: every search, fetch and decision, by agent and tool, with its outcome"]
    if plan.get("check_run"):
        lines.append("- `changes.csv`: each earlier business checked again, its decision and level before and "
                     "after, and the contact details that are new")
    (run / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_readme(run)
    return lines


NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
                "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20}
PLACE_NOUNS = (r"(locations?|stores?|shops?|branch(es)?|offices?|sites?|clinics?|venues?|outlets?|restaurants?|"
               r"markets?|cafes?|campus(es)?|practices?|showrooms?|warehouses?|plants?|centers?|centres?)")
DEFAULT_REQUEST_WORDS = ["new vendor", "vendor", "supplier", "booking", "proposal"]  # pages for outside offers;
# "wholesale" and "quote" pages are usually for the lead's own buyers, so only a config's own words add them
FORM_WORDS = ("form", "apply", "application", "request", "inquiry", "enquiry", "signup", "sign-up", "submit", "become")
REQUEST_SLUGS = ("new-vendor", "become-a-vendor", "vendor-application", "become-a-supplier", "request-for-proposal",
                 "booking-request")
SLUG_STOPWORDS = {"a", "an", "the", "for", "of", "to", "us", "our", "your", "and", "or", "with"}
MAX_LOCATIONS = 500  # a larger number in a locations note is a year, a count of something else, or an address


def locations_total_of(text: str) -> str:
    """The total locations a `locations` note states: a bare number ("1"), a number leading the note ("4: Ogden,
    Provo ..."), or a number before a word such as stores or locations ("2 stores: ...", "three locations"). Only
    the note up to its first ";" or ")" is read, so "Lake Town (opened July 2025)" states none, and a number
    above 500 or that looks like a year counts for nothing. '' when it states none."""
    t = re.split(r"[;)]", one_line(text).lower(), maxsplit=1)[0].strip()
    numbers = "|".join(NUMBER_WORDS)
    m = (re.fullmatch(r"(\d+)", t) or re.match(rf"^(\d+|{numbers})\s*(?:$|[:(]|-\s|–)", t)
         or re.search(rf"\b(\d+|{numbers})\s+(?:[a-z-]+\s+){{0,2}}{PLACE_NOUNS}\b", t))
    if not m:
        return ""
    value = int(m.group(1)) if m.group(1).isdigit() else NUMBER_WORDS[m.group(1)]
    return str(value) if 1 <= value <= MAX_LOCATIONS and not 1900 <= value <= 2100 else ""


def slug_of(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def request_rule(words) -> callable:
    """Whether a URL path names a request form: a request word with a form word in it (/vendor-application,
    /become-a-supplier, /quote-request), or a whole request phrase as a slug (/request-for-proposal, /new-vendor).
    A path naming a request word alone (/vendors, /blog/our-suppliers) is an ordinary page."""
    phrases = {slug_of(w) for w in words if "-" in slug_of(w) or " " in w.strip()} | set(REQUEST_SLUGS)
    form = {slug_of(w) for w in FORM_WORDS}
    request = {t for w in words for t in slug_of(w).split("-") if t and t not in SLUG_STOPWORDS and t not in form}

    def matches(path: str) -> bool:
        tokens = re.findall(r"[a-z0-9]+", (path or "").lower())
        joined = "-" + "-".join(tokens) + "-"
        if any(f"-{p}-" in joined for p in phrases if p):
            return True
        has_request = any(t in request or (t.endswith("s") and t[:-1] in request) for t in tokens)
        has_form = any(t in form for t in tokens) or "-sign-up-" in joined
        return has_request and has_form
    return matches


def link_words(words) -> re.Pattern:
    """A pattern for a URL path naming one of these link words: "contact us" matches /contact-us and /contactus."""
    parts = [r"[-_]?".join(re.escape(w) for w in norm(word).split()) for word in words if norm(word)]
    return re.compile(r"(^|[/_.?=-])(" + "|".join(sorted(parts, key=len, reverse=True)) + r")s?([/_.?#&=-]|$)")


def url_path(url: str) -> str:
    return "/" + url_key(url).split("/", 1)[1] if "/" in url_key(url) else ""


def backfill_fills(run: Path, plan: dict) -> dict:
    """For each final row: the contact page, request form and locations total its run logged but never recorded.
    Only pages on the lead's own site count, from its sources and the pages its run read. A contact page's path
    names a contact word (contact, get in touch, reach us, email us); a request form's names a request word with
    a form word, or a whole request phrase (request_rule). The locations total comes from the locations note."""
    collect = collect_settings(quiet_config(run_config_file(run)) if run_config_file(run) else {})
    words = (plan.get("collect") or {}).get("contact_words") or collect["contact_words"]
    contact = link_words([w for w in words if not re.search(r"location|find us", w)] or ["contact"])
    request = request_rule(list((plan.get("collect") or {}).get("request_words") or collect["request_words"])
                           + DEFAULT_REQUEST_WORDS)
    read = [first_url(a["note"]) for a in read_rows(run / "actions.csv")
            if a["kind"] == "fetch" and a["outcome"] == "ok" and first_url(a["note"]).startswith("http")]
    fills = {}
    for key, group in run_groups(run, plan, read_rows(run / "leads.csv")).items():
        website = next((r["website"] for r in group if r.get("website")), "")
        sources = [u for r in group for u in (r.get("sources") or "").split() if u.startswith("http")]
        # the lead's own site only: a business split off a site that is not its own has none to search
        candidates = [] if SPLIT_MARK in key else [u for u in sources + read if same_site(u, website)]
        found = {}
        for field, rule in (("contact_page", contact.search), ("request_form", request)):
            if any(r.get(field) for r in group):
                continue
            hit = next((u for u in candidates if rule(url_path(u)) and u not in found.values()), "")
            if hit:
                found[field] = hit
        total = next((locations_total_of(r.get("locations", "")) for r in group
                      if locations_total_of(r.get("locations", ""))), "")
        if total and not any(r.get("locations_total") for r in group):
            found["locations_total"] = total
        if found:
            fills[key] = found
    return fills


def cmd_backfill(args) -> None:
    import subprocess
    run = run_folder(args.run)
    plan = load_plan(run)
    final_path = run / "leads-final.csv"
    if not final_path.is_file():
        fail("no leads-final.csv yet: run finalize first; backfill fills the final file of a finished run")
    before = read_rows(final_path)
    backup = run / "leads-final.before-backfill.csv"
    if not backup.is_file():
        shutil.copyfile(final_path, backup)
    with locked(run):
        fills = backfill_fills(run, plan)
        write_json(run / "backfill.json", fills)
    finalize_run(run)
    after = read_rows(final_path)

    def count(rows, field, yes_only=False):
        return sum(1 for r in rows if r.get(field) and (not yes_only or r.get("decision") == "yes"))

    yes_rows = sum(1 for r in after if r.get("decision") == "yes")
    yes_before = sum(1 for r in before if r.get("decision") == "yes")
    print(f"Backfilled {run.name} from what its agents logged (the final file before is {backup.name}):")
    print()
    print(f"Rows: {len(before)} before, {len(after)} after (duplicates merged by the current rules); "
          f"yes rows: {yes_before} before, {yes_rows} after.")
    print()
    print("| Field | Yes rows before | Yes rows after | All rows after |")
    print("| --- | --- | --- | --- |")
    for field in ("contact_page", "request_form", "locations_total", "business_key", "location_key", "run_id",
                  "config_id"):
        print(f"| {field} | {count(before, field, True)} of {yes_before} | {count(after, field, True)} of {yes_rows} | "
              f"{count(after, field)} of {len(after)} |")
    print()
    print(f"Config ID: {config_id_of(run, plan)} · run ID: {run_id_of(run, plan)}")
    export = SCRIPT.parent / "export_xlsx.py"
    made = subprocess.run([sys.executable, str(export), str(run)], capture_output=True, text=True)
    print(made.stdout.strip() if made.returncode == 0 else
          "The workbook was not rebuilt: " + (made.stderr.strip() or made.stdout.strip()))
    for line in combine_after(run):
        print(line)
    missing = yes_rows - count(after, "contact_page", True)
    if missing:
        print(f"{missing} yes rows still have no contact page in the logs. A contacts rerun reads them: "
              f'`init NAME --check "{run}" --contacts`.')


def cmd_resolve(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    path = run / "resolutions.json"
    if args.same_as is not None:
        if args.field or args.value is not None:
            fail("give --same-as KEY to join two keys, or --field and --value to settle a field, not both")
        resolve_same_as(run, plan, args.key.strip(), args.same_as.strip())
        return
    if not args.field or args.value is None:
        fail("give --field and --value to settle a field, or --same-as KEY to join two keys of one business")
    field = args.field.strip().lower()
    combined = read_rows(run / COMBINED / "leads-final.csv") if joined_of(run).get("members") else []
    allowed = list(dict.fromkeys(LEAD_COLUMNS + plan["extra_columns"] + ["decision"]
                                 + [c for c in (combined[0] if combined else {}) if c not in FINAL_TAIL + KEY_COLUMNS
                                    + COMBINED_COLUMNS + ["other_contacts"]] + ["other_contacts"]))
    if field not in allowed:
        fail(f"--field must be one of {', '.join(allowed)}")
    value = one_line(args.value)
    if field == "decision" and value not in ("yes", "no"):
        fail("a decision is yes or no")
    known = ({c["key"] for c in read_rows(run / "conflicts.csv")}
             | set(final_groups(plan, read_rows(run / "leads.csv")))
             | {r[k] for r in combined for k in ("location_key", "business_key") if r.get(k)})
    if args.key not in known:
        fail(f"no business with key {args.key!r}; copy the key from conflicts.csv or summary.md")
    with locked(run):
        resolutions = read_json(path) if path.exists() else {}
        key = (same_as_chain(resolutions.get(SAME_AS) or {}, args.key) or [args.key])[-1]
        settle(resolutions, key, field, value)
        write_json(path, resolutions)
    joined = f" (the key {args.key} is joined to)" if key != args.key else ""
    print(f"settled {field} for {key}{joined}: {value}. Run finalize again to apply it."
          + (" It applies to the joined list too, after its rules: finalize rebuilds that list (or `combine`)."
             if combined or joined_of(run).get("home") else ""))


def resolve_same_as(run: Path, plan: dict, key: str, target: str) -> None:
    """Record that two keys are one business: finalize groups the first key's rows into the second's."""
    if key == target:
        fail("--key and --same-as name the same key; give two keys of one business")
    rows = read_rows(run / "leads.csv")
    path = run / "resolutions.json"
    with locked(run):
        resolutions = read_json(path) if path.exists() else {}
        joined = dict(resolutions.get(SAME_AS) or {})
        known = set(final_groups(plan, rows)) | set(joined) | set(joined.values())
        if (run / "conflicts.csv").is_file():
            known |= {c["key"] for c in read_rows(run / "conflicts.csv")}
        for k in (key, target):
            if k not in known:
                fail(f"no business with key {k!r}; copy the key from conflicts.csv, summary.md or leads-final.csv "
                     "(business_key)")
        if key in joined:
            fail(f"{key} is already joined to {joined[key]}. If all three are one business, join {joined[key]} to "
                 f"{target}: resolve RUN --key {joined[key]} --same-as {target}")
        joined[key] = target
        if key in same_as_chain(joined, target):
            fail(f"{target} is already joined to {key}: joining {key} to it too would make a loop")
        final = same_as_chain(joined, key)[-1]
        # what was settled on the key, and on any key already joined to it, moves to the key finalize reads
        movers = [key] + [k for k in joined if k != key and key in same_as_chain(joined, k)]
        moved, kept_back = [], []
        into = resolutions.setdefault(final, {})
        for mover in movers:
            users = settled_by_user(resolutions, mover)
            for field, value in (resolutions.pop(mover, None) or {}).items():
                # what the user settled on either key wins over what `merge` wrote on the other
                if field in into and not (field in users and field not in settled_by_user(resolutions, final)):
                    if into[field] != value:
                        kept_back.append(f"{field} = {value!r} (from {mover}; {final} keeps {into[field]!r})")
                else:
                    settle(resolutions, final, field, value, by_merge=field not in users)
                    moved.append(f"{field} (from {mover})")
            (resolutions.get(BY_MERGE) or {}).pop(mover, None)
        if not into:
            resolutions.pop(final)
        resolutions[SAME_AS] = joined
        write_json(path, resolutions)
    print(f"joined {key} to {final}: finalize groups their rows as one business, under {final}. "
          "Run finalize again to apply it.")
    if moved:
        print(f"moved to {final}: {', '.join(moved)}")
    for line in kept_back:
        print(f"not taken, {final} had already settled it: {line}")


MERGE_KEPT = ("leads-final.csv", "resolutions.json", "conflicts.csv", "summary.md", "leads.xlsx",
              "merge-unmatched.csv")
MERGE_LEVEL = 3  # a newer decision at this level or above (the agent read the site) replaces the master's
UNMATCHED_COLUMNS = ["kind", "from_run", "merged_at", "name", "website", "address", "decision", "confidence", "check_key", "note"]


def read_resolutions(run: Path) -> dict:
    path = run / "resolutions.json"
    return read_json(path) if path.exists() else {}


def merged_view(run: Path, plan: dict, resolutions: dict, rows: list = None) -> dict:
    """Each business (or location) of a run as finalize writes it under these resolutions: {group key: row}."""
    rows = read_rows(run / "leads.csv") if rows is None else rows
    filled = read_json(run / "backfill.json") if (run / "backfill.json").exists() else {}
    out = {}
    for key, group in join_same_as(final_groups(plan, rows), resolutions.get(SAME_AS) or {}).items():
        merged, _ = merge_group(key, group, plan["extra_columns"], resolutions.get(key, {}), plan.get("keys", 1))
        for field, value in filled.get(key, {}).items():
            if not merged.get(field):
                merged[field] = value
        out[key] = merged
    return out


def name_place(row: dict) -> tuple:
    """A business's normalized name with the town and state from its address, or () when either is missing."""
    name, (town, state) = name_key(row.get("name", "")), place_of(row.get("address", ""))
    return (name, town, state) if name and (town or state) else ()


def merge_index(view: dict, plan: dict, joined: dict) -> dict:
    """Where to find a master business: by the key a check rerun gave it (check_key), by business key, by website,
    and by name and town. A business split off a shared site (SPLIT_MARK) is never found by that site alone."""
    index = {"check": {}, "business": {}, "site": {}, "place": {}}

    def put(table, value, key):
        if value:
            index[table].setdefault(value, set()).add(key)

    for key, row in view.items():
        own = keyed_business(key, row)[0]
        for value in (key, lead_key(row, plan["one_row_per"], KEYS_VERSION), own):
            put("check", value, key)
        put("business", own, key)
        if SPLIT_MARK not in key:
            put("site", site_key(row.get("website", "")), key)
        put("place", name_place(row), key)
    for key in joined or {}:
        target = next((k for k in reversed(same_as_chain(joined, key)) if k in view), None)
        if target:
            put("check", key, target)
    return index


def matches_master(row: dict, master: dict, key: str) -> bool:
    """Whether a newer row is the master business its check_key names: the same website, or names that agree. A
    business split off a shared site must agree by name."""
    site, own = site_key(row.get("website", "")), site_key(master.get("website", ""))
    if site and site == own and SPLIT_MARK not in key:
        return True
    return names_agree(name_key(row.get("name", "")), name_key(master.get("name", "")))


def match_master(newer: dict, check_keys: list, view: dict, index: dict) -> str:
    """The master group a newer business folds into: its check_key when the row agrees with it, else its business
    key, its website, its name and town. '' when none, or more than one, fits."""
    for ck in check_keys:
        hits = [k for k in index["check"].get(ck, ()) if matches_master(newer, view[k], k)]
        if len(hits) > 1:
            hits = [k for k in hits if name_key(view[k].get("name", "")) == name_key(newer.get("name", ""))]
        if len(hits) == 1:
            return hits[0]
    for table, value in (("business", business_key(newer)), ("site", site_key(newer.get("website", ""))),
                         ("place", name_place(newer))):
        hits = index[table].get(value) if value else None
        if hits and len(hits) == 1:
            return next(iter(hits))
    return ""


def note_parts(text: str) -> list:
    return [p.strip() for p in (text or "").split(";") if p.strip()]


def fold_newer(master: dict, newer: dict, fields: list, decide: bool, run_name: str = "", settled=()) -> tuple:
    """What a newer row changes in a master business, as resolve entries, by the rule the user chose: a non-empty
    newer value wins and the old one goes to other_contacts as '<field> also: <old>'; an empty one never blanks a
    field; other_contacts is the union of both; a decision moves only at level 3 or more. What the user settled
    (`settled`, the fields' names) stands, a blank too. Returns (entry, filled, replaced, review, held): review is
    the newer decision held back for the user, held the newer values of settled fields, each (field, value)."""
    entry, filled, replaced, review, held = {}, [], [], None, []
    notes = note_parts(master.get("other_contacts"))
    seen = {norm(n) for n in notes}
    person = {"contact_name", "contact_title"}  # with one of them settled, another person's name and title both wait
    if person & set(settled) and name_key(newer.get("contact_name") or "") not in (
            "", name_key(master.get("contact_name") or "")):
        settled = set(settled) | person

    def note(text):
        if text and norm(text) not in seen:
            seen.add(norm(text))
            notes.append(text)

    for field in fields:
        new, old = one_line(newer.get(field)), one_line(master.get(field))
        if not new:
            continue
        same = SAME.get(field, norm)
        if old and (same(old) or old) == (same(new) or new):
            continue
        if field in settled:
            held.append((field, new))
            continue
        entry[field] = new
        if old:
            note(f"{field} also: {old}")
            replaced.append(field)
        else:
            filled.append(field)
    for part in note_parts(newer.get("other_contacts")):
        note(part)
    if notes != note_parts(master.get("other_contacts")):
        if "other_contacts" in settled:
            held.append(("other_contacts", "; ".join(notes)))
        else:
            entry["other_contacts"] = "; ".join(notes)
    said, level = newer.get("decision"), int(newer.get("confidence") or 0)
    if decide and said in ("yes", "no") and said != master.get("decision"):
        if level >= MERGE_LEVEL and "decision" not in settled:
            entry.update(decision=said, confidence=str(level),
                         reason=one_line(newer.get("reason")) or f"decision changed to {said} at level {level} by "
                                                                 f"the rerun {run_name}; it gave no reason")
        else:
            review = (said, str(level))
    return entry, filled, replaced, review, held


def check_rerun_of(master: Path, mplan: dict, other: Path) -> dict:
    """The plan of a run merge can fold into the master: a finalized check or contacts rerun of the master, or of
    the same search. Anything else is refused with what to run instead."""
    if other == master:
        fail(f"{other} is the master run itself; name the check reruns to fold into it")
    oplan = load_plan(other)
    if oplan.get("rerun") not in ("check", "contacts") or not oplan.get("check_run"):
        fail(f"{other.name} is not a check rerun (plan.json rerun: {oplan.get('rerun') or 'none'}). merge folds in a "
             f'rerun made with `init NAME --check "{master}"` (add --contacts for contacts only). '
             f"{other.name} is a run of new leads" + (" (a \"more\" run)" if oplan.get("prior") else "")
             + f': join puts it in {master.name}\'s list instead: `join "{other}" --to "{master}"`')
    sources = [Path(p).resolve() for p in oplan["check_run"].get("from", [])]
    if not any(s == master or s.parent == master for s in sources) and slug(oplan.get("name", "")) != slug(
            mplan.get("name", "")):
        fail(f"{other.name} checked {', '.join(s.name for s in sources) or 'other runs'}, not {master.name}, and is "
             f"a run of another search ({oplan.get('name')}); merge only a rerun of this master or of its search")
    if not (other / "leads-final.csv").is_file():
        fail(f'{other.name} is not finalized: run `finalize "{other}"` first, then merge again')
    return oplan


def yes_counts(view: dict) -> list:
    yes = [r for r in view.values() if r.get("decision") == "yes"]
    has = lambda r, f: bool(one_line(r.get(f)))
    return [("yes leads", len(yes)), ("with email", sum(has(r, "email") for r in yes)),
            ("with contact page", sum(has(r, "contact_page") for r in yes)),
            ("with request form", sum(has(r, "request_form") for r in yes)),
            ("with a named contact", sum(has(r, "contact_name") for r in yes)),
            ("neither contact page nor request form",
             sum(not has(r, "contact_page") and not has(r, "request_form") for r in yes))]


def cmd_merge(args) -> None:
    import subprocess
    master = run_folder(args.master)
    mplan = load_plan(master)
    if not (master / "leads-final.csv").is_file():
        fail(f'{master.name} is not finalized: run `finalize "{master}"` first; merge folds reruns into a final list')
    others = []
    for value in args.others:
        other = run_folder(value)
        if other not in [o for o, _ in others]:
            others.append((other, check_rerun_of(master, mplan, other)))
    others.sort(key=lambda o: (o[1].get("created") or "", o[0].name))  # oldest first: a later run's values win
    history_path = master / "merges.json"

    def merged_before() -> list:
        """The merge history, read under the master's lock; refuses a run already in it unless --again."""
        history = read_json(history_path) if history_path.exists() else []
        done_before = [o.name for o, p in others
                       if any(h.get("run") == str(o) or h.get("run_id") == run_id_of(o, p) for h in history)]
        if done_before and not args.again:
            fail(f"already merged into {master.name}: {', '.join(done_before)} (see merges.json). Give --again to "
                 "merge it once more")
        return history

    with locked(master):
        merged_before()

    resolutions = json.loads(json.dumps(read_resolutions(master)))
    joined = resolutions.get(SAME_AS) or {}
    fields = [c for c in LEAD_COLUMNS if c not in ("name", "other_contacts")] + mplan["extra_columns"]
    before = merged_view(master, mplan, resolutions)
    changed, review, held_fields, mismatched, unmatched, entries = [], [], [], [], [], []
    for other, oplan in others:
        view = merged_view(master, mplan, resolutions)
        index = merge_index(view, mplan, joined)
        decide = not (oplan.get("rerun") == "contacts" or (oplan.get("check_run") or {}).get("contacts"))
        counts = {"businesses": 0, "matched": 0, "fields_filled": 0, "fields_replaced": 0, "decisions_changed": 0,
                  "decisions_to_review": 0, "fields_to_review": 0, "mismatched": 0, "unmatched": 0}
        to_review = []  # kept in merges.json too: the report is only printed
        kept = []
        for r in read_rows(other / "leads.csv"):
            ck = r.get("check_key") or ""
            hits = index["check"].get(ck, set()) if ck else set()
            if hits and not any(matches_master(r, view[k], k) for k in hits):
                said = ", ".join(sorted(view[k].get("name", "") for k in hits))
                mismatched.append({"kind": "mismatched", "from_run": other.name, "name": r.get("name", ""),
                                   "website": r.get("website", ""), "address": r.get("address", ""),
                                   "decision": r.get("decision", ""), "confidence": r.get("confidence", ""),
                                   "check_key": ck, "note": f"check_key names {said}; this row's website and name "
                                                            "do not, so it is not merged"})
                counts["mismatched"] += 1
                continue
            kept.append(r)
        oresolutions = read_resolutions(other)
        groups = join_same_as(final_groups(oplan, kept), oresolutions.get(SAME_AS) or {})
        for key, group in groups.items():
            newer, _ = merge_group(key, group, oplan["extra_columns"], oresolutions.get(key, {}), oplan.get("keys", 1))
            counts["businesses"] += 1
            target = match_master(newer, [r["check_key"] for r in group if r.get("check_key")], view, index)
            if not target:
                unmatched.append({"kind": "unmatched", "from_run": other.name, "name": newer.get("name", ""),
                                  "website": newer.get("website", ""), "address": newer.get("address", ""),
                                  "decision": newer.get("decision", ""), "confidence": newer.get("confidence", ""),
                                  "check_key": "; ".join(sorted({r["check_key"] for r in group if r.get("check_key")})),
                                  "note": "no master business with this check_key, business key, website, or name "
                                          "and town"})
                counts["unmatched"] += 1
                continue
            counts["matched"] += 1
            old = view[target]
            settled = settled_by_user(resolutions, target)
            entry, filled, replaced, said, held = fold_newer(old, newer, fields, decide, other.name, settled)
            counts["fields_filled"] += len(filled)
            counts["fields_replaced"] += len(replaced)
            if said:
                review.append((old.get("name", ""), f"{old.get('decision')} {old.get('confidence')}".strip()
                               + (" (settled)" if "decision" in settled else ""),
                               f"{said[0]} {said[1]}", one_line(newer.get("reason")), other.name, target))
                counts["decisions_to_review"] += 1
                to_review.append({"key": target, "field": "decision", "master": old.get("decision", ""),
                                  "newer": said[0], "level": said[1], "reason": one_line(newer.get("reason"))})
            for field, value in held:
                held_fields.append((old.get("name", ""), field, one_line(old.get(field)), value, other.name, target))
                counts["fields_to_review"] += 1
                to_review.append({"key": target, "field": field, "master": one_line(old.get(field)), "newer": value})
            if "decision" in entry:
                changed.append((old.get("name", ""), f"{old.get('decision')} to {entry['decision']}",
                                entry["confidence"], entry["reason"], other.name))
                counts["decisions_changed"] += 1
            if entry:
                for field, value in entry.items():
                    settle(resolutions, target, field, value, by_merge=True)
                view[target] = {**old, **entry}
        entries.append({"run": str(other), "run_id": run_id_of(other, oplan), "merged_at": now(), "counts": counts,
                        "to_review": to_review})
    after = merged_view(master, mplan, resolutions)

    print(f"Merge into {master.name}, oldest first: {', '.join(o.name for o, _ in others)}"
          + (" (dry run: nothing is written)" if args.dry_run else ""))
    print()
    print("| Run | Businesses | Matched | Fields filled | Fields replaced | Decisions changed | To review | "
          "Mismatched | Unmatched |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for e in entries:
        c = e["counts"]
        print(f"| {Path(e['run']).name} | {c['businesses']} | {c['matched']} | {c['fields_filled']} | "
              f"{c['fields_replaced']} | {c['decisions_changed']} | "
              f"{c['decisions_to_review'] + c['fields_to_review']} | {c['mismatched']} | "
              f"{c['unmatched']} |")
    print()
    print("| Master's yes leads | Before | After |")
    print("| --- | --- | --- |")
    for (label, was), (_, now_count) in zip(yes_counts(before), yes_counts(after)):
        print(f"| {label} | {was} | {now_count} |")
    sections = [
        ("Decisions changed", ["Business", "Change", "Level", "Why now", "From run"], changed),
        (f"Decisions to review (a newer decision below level {MERGE_LEVEL}, or against one the user settled, not "
         "applied: settle with `resolve --field decision`)",
         ["Business", "Master", "Newer", "Why", "From run", "Key"], review),
        ("Fields to review (the user settled them, so the newer value is not applied: settle with `resolve --field "
         "FIELD`)", ["Business", "Field", "Master", "Newer", "From run", "Key"], held_fields),
        ("Mismatched (check_key names one business, the row another: not merged)",
         ["Business", "Website", "check_key", "From run"],
         [(m["name"], m["website"], m["check_key"], m["from_run"]) for m in mismatched]),
        ("Unmatched (no master business: not merged)", ["Business", "Website", "Decision", "From run"],
         [(u["name"], u["website"], f"{u['decision']} {u['confidence']}".strip(), u["from_run"]) for u in unmatched]),
    ]
    for title, columns, items in sections:
        print()
        print(f"## {title}: {len(items)}")
        if items:
            print()
            print("| " + " | ".join(columns) + " |")
            print("| " + " | ".join("---" for _ in columns) + " |")
            for item in items:
                print("| " + " | ".join(cell(v) for v in item) + " |")
    if args.dry_run:
        print()
        print("Dry run: nothing was written. Run it again without --dry-run to merge.")
        return

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup, n = master / f"before-merge-{stamp}", 1
    while backup.exists():
        n += 1
        backup = master / f"before-merge-{stamp}-{n}"
    backup.mkdir()
    for name in MERGE_KEPT:
        if (master / name).is_file():
            shutil.copy2(master / name, backup / name)
    with locked(master):
        write_json(master / "resolutions.json", resolutions)
        history = merged_before()  # read again: another merge may have finished meanwhile
        listed = master / "merge-unmatched.csv"
        earlier = [{**r, "from_run": r.get("from_run") or r.get("run", "")} for r in read_rows(listed)] \
            if listed.is_file() else []
        stamp_at = now()
        write_rows(listed, UNMATCHED_COLUMNS, earlier + [{**r, "merged_at": stamp_at} for r in mismatched + unmatched])
        for e in entries:
            e["backup"] = backup.name
        write_json(history_path, history + entries)
    finalize_run(master)
    print()
    print(f"Merged. The changes are resolve entries in resolutions.json, so `finalize` keeps them; the files from "
          f"before are in {backup.name}/. Mismatched and unmatched rows: merge-unmatched.csv.")
    export = SCRIPT.parent / "export_xlsx.py"
    made = subprocess.run([sys.executable, str(export), str(master)], capture_output=True, text=True)
    print(made.stdout.strip() if made.returncode == 0 else
          "The workbook was not rebuilt: " + (made.stderr.strip() or made.stdout.strip()))
    for line in combine_after(master):
        print(line)


# ---------------------------------------------------------------- joined runs

JOINED = "joined.json"  # in a home: its list of members; in a member: the home it joined
COMBINED = "combined"   # in a home: one list over every member, rebuilt at each join and each finalize of a member
COMBINED_COLUMNS = ["decisions", "seen_in_runs", "last_found_at"]  # after a run's own final columns
MEMBER_COLUMNS = ["run_id", "run", "config", "role", "joined_at", "finalized", "rows"]
CONFIG_SUFFIX = re.compile(r"(\.(proposed|toml|json))+$", re.I)
VOTES = re.compile(r"yes (\d+) / no (\d+)")


def search_of(plan: dict) -> str:
    """A run's search: the saved config it ran, by name, without .proposed.toml and the like. Two runs are of one
    search when these match."""
    file = Path(plan.get("saved_config") or "").name or Path(plan.get("config") or "").name
    name = CONFIG_SUFFIX.sub("", file)
    return name if name and name != "config" else slug(plan.get("name") or "")


def joined_of(run: Path) -> dict:
    """RUN/joined.json: a home's list of members, or the home a member joined; {} for a run that joined none."""
    path = run / JOINED
    try:
        data = read_json(path) if path.is_file() else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def beside(run: Path, name: str, path: str = ""):
    """The run folder a joined.json names: the folder of that name beside this one, else the path it kept; None
    when neither is a run folder."""
    for found in (run.parent / name if name else None, Path(path) if path else None):
        if found and (found / "plan.json").is_file():
            return found.resolve()
    return None


def find_home(run: Path):
    """The home a run belongs to: itself when it joined none or is a home; None when the home it joined is gone."""
    record = joined_of(run)
    if not record.get("home") or "members" in record:
        return run
    return beside(run, record["home"], record.get("path", ""))


def home_of(run: Path) -> Path:
    found = find_home(run)
    if not found:
        record = joined_of(run)
        fail(f"{run.name} joined {record.get('home')}, which is no longer beside it or at "
             f"{record.get('path') or 'the path it kept'}. Put that run folder back, or take {run.name} out of its "
             f'list with `join "{run}" --undo`.')
    return found


def member_entry(run: Path, plan: dict, how: str) -> dict:
    return {"run": run.name, "run_id": run_id_of(run, plan), "config": search_of(plan), "joined_at": now(),
            "how": how, "path": str(run)}


def members_of(home: Path) -> list:
    """A home's members in the order they joined, the home first: each one's joined.json entry with its folder
    (None when the folder is gone). A run that joined none is one member: its own home."""
    entries = joined_of(home).get("members") or []
    if not entries:
        plan = load_plan(home)
        entries = [{**member_entry(home, plan, "home"), "joined_at": ""}]
    return [{**e, "folder": home if e.get("run") == home.name else beside(home, e.get("run", ""), e.get("path", ""))}
            for e in entries]


def is_final(run: Path) -> bool:
    """Whether a run's leads-final.csv is current: there, and written after the last decision."""
    final, leads = run / "leads-final.csv", run / "leads.csv"
    return final.is_file() and (not leads.is_file() or final.stat().st_mtime >= leads.stat().st_mtime)


def member_final(run: Path, plan: dict) -> tuple:
    """(a run's rows as finalize writes them, whether they are final): leads-final.csv once finalized; mid-run, its
    decisions merged now the way finalize merges them."""
    if is_final(run):
        return read_rows(run / "leads-final.csv"), True
    state = read_json(run / "state.json")
    rows = [r for r in read_rows(run / "leads.csv")
            if r.get("decision") in ("yes", "no") and r.get("agent") and r.get("checked_at")]
    return final_rows(run, plan, state, rows)[0], False


def location_parts(row: dict) -> tuple:
    """(location key without a street, street) of a final row. finalize adds the street to the key only when one
    business has two streets in one town; a row keyed without one gives the street its address starts with."""
    business = row.get("business_key") or business_key(row)
    key = row.get("location_key") or location_key(row)
    street = ""
    if key == business or key.startswith(business + "|"):
        rest = key[len(business):].split("|")[1:]
        cut = 2 if business.startswith("site:") else 0  # a site key's location adds town and state
        if len(rest) > cut:
            key, street = "|".join([business] + rest[:cut]), "|".join(rest[cut:])
    return key, street or street_of(row)


def location_groups(rows: list, joined: dict) -> dict:
    """Final rows of several runs, one group per location, grouped the way finalize groups a run's rows: by
    location; a row with no website (or on a listing) joins its own-site location of the same name, town and
    state; a business's row with no town joins its one located row; rows of one business and town split by street
    only when they name two streets; and the keys the user joined with `resolve --same-as` are one."""
    groups = {}
    for r in rows:
        base, r["_street"] = location_parts(r)
        groups.setdefault(base, []).append(r)
    groups = join_nameless(groups)
    by_business = {}
    for key in groups:
        if key.startswith("site:") and key.count("|") == 2:
            by_business.setdefault(key.split("|", 1)[0], []).append(key)
    for business, keys in by_business.items():
        blank = f"{business}||"
        placed = [k for k in keys if k != blank]
        if blank in groups and len(placed) == 1:
            groups[placed[0]] = groups[placed[0]] + groups.pop(blank)
    split = {}
    for key, group in groups.items():
        streets = list(dict.fromkeys(r["_street"] for r in group if r["_street"]))
        for r in group:
            split.setdefault(key if len(streets) < 2 else f"{key}|{r['_street'] or streets[0]}", []).append(r)
    out = join_same_as(split, joined)
    for key in list(out):  # a business joined to another: its locations join that business's same location
        for a in joined:
            if key in out and key.startswith(a + "|"):
                target = next((t + key[len(a):] for t in reversed(same_as_chain(joined, a))
                               if t + key[len(a):] in out and t + key[len(a):] != key), None)
                if target:
                    out[target] = out[target] + out.pop(key)
    return out


def same_place(field: str, a: str, b: str) -> bool:
    """Two values of one field that say the same; an address with no street says the same as one in its town."""
    same = SAME.get(field, norm)
    if field == "address":
        ka, kb = address_key(a), address_key(b)
        if not ka.split("|")[0] or not kb.split("|")[0]:
            return ka.split("|", 1)[1] == kb.split("|", 1)[1]
    return (same(a) or a) == (same(b) or b)


def fold_location(older: dict, newer: dict, extra: list) -> dict:
    """A location a newer member found again. A blank takes the other's value. A contact field the two give
    differently keeps the newer value, and the older goes to other_contacts as '<field> also: <old>' (as `merge`
    writes it); any other field keeps the newer. other_contacts and sources: both, newer first, no repeats."""
    out, also = dict(older), []
    for field in list(CHANGE_FIELDS) + ["locations"] + extra:
        new, old = one_line(newer.get(field)), one_line(older.get(field))
        if not new:
            continue
        if old and same_place(field, old, new):
            if field == "address" and not address_key(old).split("|")[0]:
                out[field] = new  # the same town, and the newer names the street
            continue
        out[field] = new
        if old and field in CHANGE_FIELDS:
            also.append(f"{field} also: {old}")
    notes, seen = [], set()
    for part in note_parts(newer.get("other_contacts")) + also + note_parts(older.get("other_contacts")):
        if norm(part) not in seen:
            seen.add(norm(part))
            notes.append(part)
    out["other_contacts"] = "; ".join(notes)
    out["sources"] = " ".join(dict.fromkeys((newer.get("sources") or "").split() + (older.get("sources") or "").split()))
    return out


def tidy_contacts(row: dict) -> str:
    """other_contacts without the values the row now shows itself."""
    keep = []
    for part in note_parts(row.get("other_contacts")):
        field, said, value = part.partition(" also: ")
        if said and row.get(field) and same_place(field, value, row[field]):
            continue
        if not said and any(row.get(f) and SAME[f](part) and SAME[f](part) == SAME[f](row[f]) for f in ("email", "phone")):
            continue
        keep.append(part)
    return "; ".join(keep)


def combine_location(key: str, rows: list, searches: list, extra: list, settled: dict = None,
                     said_in: dict = None) -> dict:
    """One location from the rows members hold of it (each tagged with its member's age and search). Contacts:
    fold_location, oldest member first. Decisions: within one search a newer member's replaces the older one only at
    level 3 or more; searches never merge, each keeps its own in `decisions`, and the row says yes when any search
    does (at the highest yes level), else no (at the highest no level). The run, config and first find are the
    member's that found it first; seen_in_runs lists every member that found it, oldest first. Last, what the user
    settled overrules the rules: a decision settled on a member of one search (`said_in`, by search) holds in that
    search only, at the newest round of it that said it; what was settled with `resolve` on the home (`settled`)
    holds in every search, a settled decision taking, in each, the newest round that said it."""
    rows = sorted(rows, key=lambda r: (r["_age"], r.get("checked_at") or ""))
    settled = settled or {}
    by_search = {}
    for r in rows:
        level = int(r.get("confidence") or 0)
        if r["_search"] not in by_search or level >= MERGE_LEVEL:
            by_search[r["_search"]] = (r.get("decision", ""), level, r)
    order = [s for s in searches if s in by_search]
    said_in = {s: d for s, d in (said_in or {}).items() if s in by_search and d in ("yes", "no")}
    for s, want in said_in.items():
        if by_search[s][0] != want:
            rounds = [r for r in rows if r["_search"] == s and r.get("decision") == want]
            last = rounds[-1] if rounds else by_search[s][2]
            by_search[s] = (want, int(last.get("confidence") or 0) if rounds else 0, last)
    said = settled.get("decision")
    if said in ("yes", "no"):
        for s in order:
            rounds = [r for r in rows if r["_search"] == s and r.get("decision") == said]
            if by_search[s][0] != said and rounds:
                by_search[s] = (said, int(rounds[-1].get("confidence") or 0), rounds[-1])
    seen = list(dict.fromkeys(r["_run"] for r in rows))
    out = dict(rows[0])
    if len(rows) > 1:
        for newer in rows[1:]:
            out = fold_location(out, newer, extra)
        first = min(rows, key=lambda r: (r.get("checked_at") or "~", r["_age"]))
        for column in ("run_id", "config_id", "checked_at", "found_by", "found_via", "location_of", "found_before"):
            out[column] = first.get(column, "")
        out["name"] = next((r["name"] for r in rows if r.get("name")), "")
        out["times_found"] = str(sum(int(r.get("times_found") or 1) for r in rows))
        votes = [VOTES.search(r.get("votes") or "") for r in rows]
        if all(votes):
            out["votes"] = f"yes {sum(int(v.group(1)) for v in votes)} / no {sum(int(v.group(2)) for v in votes)}"
        for column in ("conflicts", "method", "tools"):
            out[column] = union(rows, column)
        out["location_key"] = key
        out["business_key"] = next((r["business_key"] for r in rows if r.get("business_key")
                                    and (key == r["business_key"] or key.startswith(r["business_key"] + "|"))),
                                   first.get("business_key", ""))
        out["other_contacts"] = tidy_contacts(out)
    if len(rows) > 1 or said in ("yes", "no") or said_in:
        chosen = [by_search[s] for s in order if by_search[s][0] == (said or "yes")] or (
            [] if said else [by_search[s] for s in order])
        if chosen:
            decision, level, source = max(chosen, key=lambda d: d[1])
            out.update(decision=decision, confidence=str(level) if level else "", reason=source.get("reason", ""))
        else:  # settled on a decision no round made
            out.update(decision=said, confidence="")
    for field, value in settled.items():  # a settled value wins, even an empty one
        if field in out or field in ("confidence", "reason", "other_contacts"):
            out[field] = value
    out["decisions"] = "; ".join(f"{s}: {by_search[s][0]} {by_search[s][1] or ''}".strip() for s in order)
    out["seen_in_runs"] = "; ".join(seen)
    out["last_found_at"] = max(r.get("checked_at") or "" for r in rows)
    return {k: v for k, v in out.items() if not k.startswith("_")}


def combine_rows(parts: list, settled: dict = None, held: dict = None) -> list:
    """One row per location over every member's rows. parts: one per member in the order they joined, each
    {"run_id", "search", "created", "rows", "extra", "same_as"}, its rows as finalize writes them (or would, mid-run).
    A member is older than another when it started first. settled: the resolve entries of every run in the list,
    by key (a location's or its business's), applied after the rules: a list of layers (list_settled), each over the
    ones before it, or one dict. A layer is (search, entries) or entries alone: a member's layer names its search, so
    a decision settled there holds in that search only (its confidence and reason are in its rows already); the
    home's names none, and holds in every search. One member's rows come back as they are, with the three joined
    columns added. held, when given, is filled with which members hold each business of the list, under their own
    keys: {business_key: {run_id: [the member's business keys]}}."""
    by_age = sorted(range(len(parts)), key=lambda i: (parts[i].get("created") or "", i))
    age = {i: n for n, i in enumerate(by_age)}
    searches = list(dict.fromkeys(p["search"] for p in parts))
    extra = list(dict.fromkeys(c for p in parts for c in p.get("extra") or []))
    rows = [{**r, "_age": age[i], "_search": p["search"], "_run": p["run_id"]}
            for i, p in enumerate(parts) for r in p["rows"]]
    if len(parts) == 1:
        groups = {str(n): [r] for n, r in enumerate(rows)}
    else:
        joined = {}
        for p in parts:
            joined.update(p.get("same_as") or {})
        groups = location_groups(rows, joined)
    layers = []
    for layer in settled if isinstance(settled, list) else [settled]:
        search, entries = layer if isinstance(layer, tuple) else (None, layer)
        layers.append((search, {k: v for k, v in (entries or {}).items() if k != SAME_AS and isinstance(v, dict)}))
    out = []
    for key, group in groups.items():
        own = key if len(parts) > 1 else group[0].get("location_key", "")
        entry, said_in = {}, {}
        for search, layer in layers:  # within a run, its location's entry over its business's; a later run over both
            for k in list(dict.fromkeys(r.get("business_key") or "" for r in group)) + [own]:
                found = layer.get(k, {})
                if search is None:
                    entry.update(found)
                    continue
                if found.get("decision") in ("yes", "no"):
                    said_in[search] = found["decision"]
                entry.update({f: v for f, v in found.items() if f not in ("decision", "confidence", "reason")})
        row = combine_location(key, group, searches, extra, entry, said_in)
        if len(parts) > 1:
            row["location_key"] = key
        if held is not None:
            for r in group:
                mine = held.setdefault(row.get("business_key") or "", {}).setdefault(r["_run"], [])
                if r.get("business_key") and r["business_key"] not in mine:
                    mine.append(r["business_key"])
        out.append(row)
    out.sort(key=lambda r: (r["decision"] != "yes", -int(r["confidence"] or 0), r["name"].lower()))
    return out


def list_settled(home: Path, folders: list) -> list:
    """What the user settled with `resolve` on any run of a joined list, for the whole list: one layer per run, in
    the order the runs started, then the home's, each over the ones before it (combine_rows). A member's layer is
    (its search, its entries), since a decision settled on it holds in its search only; the home's is its entries
    alone, for every search. A field settled on a member otherwise loses to the merge rules (a settled decision
    carries no level). The entries `merge` wrote on each run come first, in layers of their own that hold in that
    run's search, so what the user settled on any run is over them all. None for a run on its own: its finalize
    applied them already."""
    if len(folders) <= 1:
        return []
    def started(folder):
        try:
            return load_plan(folder).get("created") or ""
        except (OSError, ValueError, SystemExit):
            return ""
    def search(folder):
        try:
            return search_of(load_plan(folder))
        except (OSError, ValueError, SystemExit):
            return ""
    members = sorted((f for f in folders if f != home), key=started)
    merged = [(search(folder), entries_from(read_resolutions(folder), True)) for folder in members + [home]]
    return (merged + [(search(folder), entries_from(read_resolutions(folder), False)) for folder in members]
            + [entries_from(read_resolutions(home), False)])


def home_settled(home: Path, parts: list) -> list:
    """The resolve entries every run of a home's list recorded, for its joined list (list_settled)."""
    return list_settled(home, [p["folder"] for p in parts if p.get("folder")])


def member_parts(home: Path) -> tuple:
    """(parts for combine_rows, a members.csv row per member, the members whose folders are gone)."""
    parts, listed, missing = [], [], []
    for m in members_of(home):
        folder = m["folder"]
        if not folder:
            missing.append(m.get("run", ""))
            continue
        plan = load_plan(folder)
        rows, final = member_final(folder, plan)
        search = m.get("config") or search_of(plan)
        parts.append({"run_id": run_id_of(folder, plan), "search": search, "created": plan.get("created") or "",
                      "rows": rows, "extra": plan.get("extra_columns", []), "folder": folder,
                      "same_as": read_resolutions(folder).get(SAME_AS) or {}})
        listed.append({"run_id": run_id_of(folder, plan), "run": folder.name, "config": search,
                       "role": "home" if folder == home else "member", "joined_at": m.get("joined_at", ""),
                       "finalized": "yes" if final else "no", "rows": len(rows)})
    return parts, listed, missing


def combined_readme(home: Path, listed: list, missing: list, rows: int) -> str:
    plan = load_plan(home)
    lines = [f"# {plan.get('name') or home.name}: the joined list", "",
             f"Every run joined to `{home.name}`, in one list: {rows} rows, one per location. Rebuilt at every join and "
             "every `finalize` of a member; `leadbook.py combine` rebuilds it by hand.", "",
             "| Run | Search | Role | Joined | Finalized | Rows |", "| --- | --- | --- | --- | --- | --- |"]
    lines += [f"| {m['run']} | {m['config']} | {m['role']} | {m['joined_at'] or '-'} | {m['finalized']} | {m['rows']} |"
              for m in listed]
    live = [m["run"] for m in listed if m["finalized"] == "no"]
    lines += ["", "## Files", "",
              "- `leads-final.csv`: one row per location over every run, with each run's own columns and three more: "
              "`decisions` (each search's decision and level), `seen_in_runs` (every run that found it, oldest first) "
              "and `last_found_at` (the newest find)",
              "- `leads.xlsx`: the workbook built from it, with Status and Notes columns to work from",
              "- `members.csv`: the runs above", ""]
    if live:
        lines += [f"Live: {', '.join(live)} {'was' if len(live) == 1 else 'were'} not finalized when this was built, so "
                  "their rows are merged the way finalize merges them, with conflicts not settled yet.", ""]
    if missing:
        lines += [f"Left out: {', '.join(missing)}, whose folders are gone.", ""]
    return "\n".join(lines)


def combine_home(home: Path, workbook: bool = True) -> list:
    """Rebuild HOME/combined/ (leads-final.csv, members.csv, README.md and the workbook) from every member; the
    lines to print."""
    import subprocess
    parts, listed, missing = member_parts(home)
    rows = combine_rows(parts, home_settled(home, parts))
    extra = list(dict.fromkeys(c for p in parts for c in p["extra"]))
    folder = home / COMBINED
    folder.mkdir(exist_ok=True)
    write_rows(folder / "leads-final.csv", LEAD_COLUMNS + extra + FINAL_TAIL + KEY_COLUMNS + COMBINED_COLUMNS, rows)
    write_rows(folder / "members.csv", MEMBER_COLUMNS, listed)
    (folder / "README.md").write_text(combined_readme(home, listed, missing, len(rows)), encoding="utf-8")
    yes = sum(1 for r in rows if r["decision"] == "yes")
    lines = [f"Combined {len(listed)} run{'s' if len(listed) != 1 else ''} into {folder}: {len(rows)} locations, "
             f"{yes} yes (the runs' own rows: {sum(m['rows'] for m in listed)})."]
    live = [m["run"] for m in listed if m["finalized"] == "no"]
    if live:
        lines.append(f"Live rows from {', '.join(live)}: not finalized yet; `finalize` rebuilds this list as each ends.")
    if missing:
        lines.append(f"Left out: {', '.join(missing)}, whose folders are gone.")
    if workbook:
        export = SCRIPT.parent / "export_xlsx.py"
        made = subprocess.run([sys.executable, str(export), str(home), "--combined"], capture_output=True, text=True)
        lines.append(made.stdout.strip() if made.returncode == 0 else
                     "The combined workbook was not rebuilt: " + (made.stderr.strip() or made.stdout.strip()))
    return lines


def combine_after(run: Path) -> list:
    """For a run in a joined list: rebuild its home's combined files; the lines to print."""
    if not joined_of(run).get("home"):
        return []
    found = find_home(run)
    if not found:
        return [f"{run.name} joined {joined_of(run)['home']}, which is gone: no combined list was rebuilt."]
    return combine_home(found)


def old_dashboards(home: Path, out: Path) -> list:
    """The dashboards runs in a home's list made of their own before they joined, each named once: [(run, link)]
    not named before. out/retired.json (in the home's dashboard folder) keeps the ones named."""
    if not joined_of(home).get("members"):
        return []
    path = out / "retired.json"
    try:
        named = read_json(path) if path.is_file() else {}
    except (OSError, ValueError):
        named = {}
    found = []
    for m in members_of(home):
        folder = m["folder"]
        own = folder / "dashboard" / "artifact.json" if folder and folder != home else None
        if own and own.is_file() and folder.name not in named:
            try:
                link = read_json(own).get("url") or ""
            except (OSError, ValueError):
                link = ""
            found.append((folder.name, link))
            named[folder.name] = {"url": link, "named_at": now()}
    if found:
        out.mkdir(parents=True, exist_ok=True)
        write_json(path, named)
    return found


def old_dashboard_line(home: Path, run: str, link: str) -> str:
    return (f"{run}'s own dashboard{f' ({link})' if link else ''} is no longer updated: its leads are in "
            f"{home.name}'s dashboard now. It stays as it was; delete it only if the user asks.")


def refresh_line(home: Path) -> str:
    return (f'Next: refresh the home\'s dashboard: `python3 "{SCRIPT.parent / "refresh.py"}" "{home}"` (a dashboard '
            "keeper does it at its next round), then `dashboard.py sync` as usual.")


def join_run(run: Path, home: Path, how: str) -> list:
    """Add a run to a home's list: the home's joined.json lists it, its own names the home. Rebuilds the combined
    files; the lines to print."""
    plan, hplan = load_plan(run), load_plan(home)
    for folder, p in ((run, plan), (home, hplan)):
        if p.get("rerun") in ("check", "contacts") or p.get("check_run"):
            fail(f"{folder.name} is a {p.get('rerun') or 'check'} rerun: it decides earlier businesses again, so "
                 f"`merge` folds it into the run it checked (`merge MASTER \"{folder}\"`). join is for runs of new "
                 "leads.")
    if run == home:
        fail(f"{run.name} can't join itself" + (" (the run named with --to is a member of it)"
                                                if joined_of(home).get("members") else ""))
    record = joined_of(run)
    others = [m.get("run") for m in record.get("members") or [] if m.get("run") != run.name]
    if others:
        fail(f"{run.name} is itself a home: {', '.join(others)} joined it. Take them out first "
             f'(`join MEMBER --undo`), or join {home.name} to it: `join "{home}" --to "{run}"`.')
    if record.get("home") and "members" not in record:
        if find_home(run) == home:
            return [f"{run.name} is already in {home.name}'s list."]
        fail(f'{run.name} is already in {record["home"]}\'s list; take it out first with `join "{run}" --undo`.')
    with locked(home):
        members = joined_of(home).get("members") or [member_entry(home, hplan, "home")]
        members = [m for m in members if m.get("run") != run.name] + [member_entry(run, plan, how)]
        write_json(home / JOINED, {"home": home.name, "members": members})
        write_json(run / JOINED, {"home": home.name, "path": str(home)})
    searches = list(dict.fromkeys(m["config"] for m in members))
    return ([f"Joined {run.name} to {home.name}: {len(members)} runs in its list"
             + (f", of {len(searches)} searches ({', '.join(searches)}): each keeps its own decision on a location"
                if len(searches) > 1 else "") + "."]
            + combine_home(home))


def undo_join(run: Path, to: str) -> tuple:
    """Take a member out of its home's list: both folders as they were before it joined, and the combined files
    rebuilt (or gone, when the home is on its own again). (The lines to print, the home or None.)"""
    record = joined_of(run)
    others = [m.get("run") for m in record.get("members") or [] if m.get("run") != run.name]
    if others:
        fail(f"{run.name} is the home of {', '.join(others)}: take each of them out instead (`join MEMBER --undo`).")
    if not record.get("home") or "members" in record:
        fail(f"{run.name} has joined no run: nothing to undo.")
    home = find_home(run)
    if to and home and home_of(run_folder(to)) != home:
        fail(f"{run.name} is in {home.name}'s list, not {Path(to).name}'s.")
    if not home:
        (run / JOINED).unlink()
        return [f"Took {run.name} out: the home it joined ({record['home']}) is gone, so only its own record "
                "changed."], None
    with locked(home):
        members = [m for m in joined_of(home).get("members") or [] if m.get("run") != run.name]
        if len(members) > 1:
            write_json(home / JOINED, {"home": home.name, "members": members})
        else:
            (home / JOINED).unlink(missing_ok=True)
        (run / JOINED).unlink()
    lines = [f"Took {run.name} out of {home.name}'s list: it keeps its own list and dashboard again."]
    if len(members) > 1:
        return lines + combine_home(home), home
    folder = home / COMBINED
    kept = [n for n in ("notes.csv", "workbook-edits.csv") if read_rows(folder / n)]
    for name in ("leads-final.csv", "members.csv", "README.md", "leads.xlsx", "dashboard-notes.csv",
                 "notes.csv", "workbook-edits.csv"):
        if name not in kept:
            (folder / name).unlink(missing_ok=True)
    shutil.rmtree(folder / "exports", ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    lines.append(f"{home.name} is on its own again: its combined files are gone"
                 + (f" (kept: {', '.join(f'combined/{n}' for n in kept)}, the status and notes typed in the combined "
                    "workbook)." if kept else "."))
    return lines, home


def cmd_join(args) -> None:
    run = run_folder(args.run)
    if args.undo:
        lines, home = undo_join(run, args.to)
        print("\n".join(lines))
        if home:
            print(refresh_line(home))
        print(f'If {run.name} keeps a dashboard of its own, refresh it too: `python3 "{SCRIPT.parent / "refresh.py"}" '
              f'"{run}"`.')
        return
    if not args.to:
        fail("give --to HOME: the run to join, or any run already in its list")
    home = home_of(run_folder(args.to))
    print("\n".join(join_run(run, home, "asked")))
    print(refresh_line(home))


def cmd_combine(args) -> None:
    home = home_of(run_folder(args.run))
    print("\n".join(combine_home(home)))
    print(refresh_line(home))


VERDICTS = {
    "fit": "fit", "f": "fit", "yes": "fit", "y": "fit", "good": "fit", "1": "fit",
    "not": "not", "no": "not", "n": "not", "bad": "not", "not fit": "not", "not a fit": "not", "0": "not",
    "unsure": "unsure", "u": "unsure", "?": "unsure", "maybe": "unsure", "skip": "unsure",
}
RISKY = {("yes", 2), ("yes", 3), ("no", 1), ("no", 2)}  # the calls most worth a person's check


def rating_sample(final: list, size: int, picker: random.Random) -> list:
    """A mix to rate: one of every decision and level first, then yes and no in turn, risky levels twice as likely."""
    groups = {}
    for r in final:
        if r["decision"] in ("yes", "no") and str(r.get("confidence") or "").isdigit():
            groups.setdefault((r["decision"], int(r["confidence"])), []).append(r)
    order = sorted(groups, key=lambda g: (g[0] != "yes", -g[1]))
    picked = [picker.choice(groups[g]) for g in order][:size]
    rest = {d: [(r, 2 if (d, int(r["confidence"])) in RISKY else 1)
                for g in order if g[0] == d for r in groups[g] if r not in picked] for d in ("yes", "no")}
    turn = "yes"
    while len(picked) < size and (rest["yes"] or rest["no"]):
        side = turn if rest[turn] else ("no" if turn == "yes" else "yes")
        choice = picker.choices(range(len(rest[side])), weights=[w for _, w in rest[side]])[0]
        picked.append(rest[side].pop(choice)[0])
        turn = "no" if turn == "yes" else "yes"
    picker.shuffle(picked)
    return picked


def verdict_of(row: dict) -> str:
    """fit, not or unsure from the user's mark."""
    return VERDICTS.get((row.get("user_says") or "").strip().lower(), "")


def level_name(plan: dict, value) -> str:
    try:
        level = int(value)
    except (TypeError, ValueError):
        return str(value or "")
    if level in CONFIDENCE_KEY:
        return f"{level} {CONFIDENCE_KEY[level][0]}"
    return str(level)


def cmd_rate(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    path = run / "rate-me.csv"
    if not path.is_file():
        fail("no rate-me.csv yet: run finalize first")
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        columns, rows = list(reader.fieldnames or []), list(reader)
    for column in ("n", "why"):
        if column not in columns:
            columns = (["n"] if column == "n" else []) + columns + (["why"] if column == "why" else [])
    for i, r in enumerate(rows, 1):
        r["n"] = r.get("n") or str(i)
    by_n = {r["n"]: r for r in rows}
    changed = []
    for item in args.ratings:
        numbers, sep, rest = item.partition("=")
        verdict, _, why = rest.partition(":")
        verdict = VERDICTS.get(verdict.strip().lower())
        if not sep or not verdict:
            fail(f'"{item}": write N=fit, N=not or N=unsure, with ": why" after it if you like (e.g. "3=not: a reseller")')
        for n in (x.strip() for x in numbers.replace(" ", ",").split(",") if x.strip()):
            if n not in by_n:
                fail(f"no row {n} in rate-me.csv (rows 1 to {len(rows)})")
            by_n[n]["user_says"], by_n[n]["why"] = verdict, one_line(why)
            changed.append(n)
    if changed:
        write_rows(path, columns, rows)
        print(f"rated {len(changed)}: " + ", ".join(f"{n}={by_n[n]['user_says']}" for n in changed))
    rated = [r for r in rows if verdict_of(r)]
    left = [r for r in rows if not verdict_of(r)]
    print(f"{len(rated)} of {len(rows)} rated.")
    if not left:
        print("Every row is rated. Run `score`, then `learn`.")
        return
    if args.show or not changed:
        extra = [c for c in plan.get("extra_columns", []) if c in columns]
        print()
        print("| # | Business | Agents said | Level | Why the agents said so | Contact |" + "".join(f" {c} |" for c in extra))
        print("| --- | --- | --- | --- | --- | --- |" + " --- |" * len(extra))
        for r in left[:args.count]:
            business = cell(r["name"]) + (f" ({cell(r['website'])})" if r.get("website") else "")
            contact = " · ".join(cell(r.get(c, "")) for c in ("contact_name", "contact_title") if r.get(c))
            print(f"| {r['n']} | {business} | {r['decision']} | {level_name(plan, r['confidence'])} | "
                  f"{cell(r['reason'])} | {contact or '-'} |" + "".join(f" {cell(r.get(c, ''))} |" for c in extra))
        print()
        print('Ask the user for each: fit, not a fit, or unsure, and why. Then record them: '
              f'`rate "{run}" "N=fit" "N=not: why" "N=unsure"`.')


def cmd_score(args) -> None:
    run = run_folder(args.run)
    plan = load_plan(run)
    rows = read_rows(run / "rate-me.csv")
    rated = [(r, verdict_of(r)) for r in rows if verdict_of(r) in ("fit", "not")]
    unsure = sum(1 for r in rows if verdict_of(r) == "unsure")
    if not rated:
        fail("no rows rated yet: run `rate` (fit, not or unsure for each row of rate-me.csv)")
    agree = lambda r, v: (r["decision"] == "yes") == (v == "fit")
    lines = ["## Rated sample", "",
             f"- Rated {len(rated)} of {len(rows)}" + (f" ({unsure} unsure, left out)" if unsure else "")
             + f". You agreed with {sum(agree(r, v) for r, v in rated)} ({pct(sum(agree(r, v) for r, v in rated), len(rated))}%)."]
    shares = {}
    for decision in ("yes", "no"):
        subset = [agree(r, v) for r, v in rated if r["decision"] == decision]
        if subset:
            shares[decision] = pct(sum(subset), len(subset))
            lines.append(f"- {decision} decisions you agreed with: {sum(subset)} of {len(subset)} ({shares[decision]}%)")
    by_level = {}
    lines += ["", "| Decision | Level | Rated | You agreed |", "| --- | --- | --- | --- |"]
    for decision in ("yes", "no"):
        for level in range(5, 0, -1):
            band = [agree(r, v) for r, v in rated if r["decision"] == decision and str(r["confidence"]) == str(level)]
            if band:
                by_level[f"{decision} {level}"] = pct(sum(band), len(band))
                lines.append(f"| {decision} | {level_name(plan, level)} | {len(band)} | {by_level[f'{decision} {level}']}% |")
    sure = [agree(r, v) for r, v in rated if str(r["confidence"]) in ("4", "5")]
    unsure_calls = [agree(r, v) for r, v in rated if str(r["confidence"]) in ("2", "3")]
    if len(sure) >= 3 and len(unsure_calls) >= 3 and pct(sum(sure), len(sure)) < pct(sum(unsure_calls), len(unsure_calls)):
        lines += ["", f"Calibration: you agreed with the 4s and 5s less ({pct(sum(sure), len(sure))}%) than with "
                  f"the 2s and 3s ({pct(sum(unsure_calls), len(unsure_calls))}%). The agents' sure calls are the "
                  "ones to look at: `learn` shows them."]
    else:
        lines += ["", "Calibrated means you agree more often as the level rises."]
    wrong_yes = [(r, v) for r, v in rated if r["decision"] == "yes" and v == "not"]
    missed = [(r, v) for r, v in rated if r["decision"] == "no" and v == "fit"]
    for title, group in (("Yes calls you said are not a fit", wrong_yes), ("No calls you said are a fit", missed)):
        if group:
            lines += ["", f"{title}:"]
            lines += [f"- {r['name']} ({level_name(plan, r['confidence'])}): you said {r.get('why') or 'no reason given'}; "
                      f"the agents said {r['reason']}" for r, _ in group]
    with editing(run) as state:
        by_profile = {}
        for r, v in rated:
            if r["decision"] != "yes":
                continue
            agents = [a.strip() for a in (r.get("found_by") or "").replace(";", ",").split(",") if a.strip()]
            for name in {agent_profile(state["agents"][a], plan) for a in agents if a in state["agents"]}:
                by_profile.setdefault(name, []).append(agree(r, v))
        by_profile = {name: pct(sum(oks), len(oks)) for name, oks in by_profile.items()}
        state["score"] = {"at": now(), "rated": len(rated), "yes_right_share": shares.get("yes"),
                          "no_right_share": shares.get("no"), "by_profile": by_profile, "by_level": by_level}
    if len(by_profile) > 1:
        lines += ["", "Rated yes leads you agreed with, by model and effort: "
                  + " · ".join(f"{name} {share}%" for name, share in sorted(by_profile.items()))]
    log = home() / "ratings" / f"{slug(plan['name'])}.csv"
    history = [r for r in read_rows(log) if r.get("run") != str(run)] if log.is_file() else []
    history.append({"at": now(), "run": str(run), "rated": len(rated),
                    "agreed": pct(sum(agree(r, v) for r, v in rated), len(rated)),
                    "yes_agreed": shares.get("yes", ""), "no_agreed": shares.get("no", "")})
    log.parent.mkdir(parents=True, exist_ok=True)
    write_rows(log, ["at", "run", "rated", "agreed", "yes_agreed", "no_agreed"], history)
    if len(history) > 1:
        lines += ["", f"Agreement over this search's rated runs, oldest first: "
                  + " → ".join(f"{h['agreed']}%" for h in history) + f" (log: {log})"]
    lines += ["", "Next: `learn` turns these ratings into proposed edits to the config."]
    text = "\n".join(lines) + "\n"
    with open(run / "summary.md", "a", encoding="utf-8") as handle:
        handle.write("\n" + text)
    print(text)


def learn_target(run: Path, plan: dict, into: str) -> tuple:
    """The saved config a proposal changes, and the file it starts from: this search's, or --into NAME's."""
    record = run / "learn.json"
    stored = read_json(record).get("into", "") if record.is_file() else ""
    name = one_line(into) or stored or plan["name"]
    path = saved_config(name)
    if into and not path:
        fail(f"no saved config named {into!r}. Saved configs: {', '.join(saved_names()) or 'none'}")
    if path:
        name = one_line(quiet_config(path).get("name")) or name
        return name, path, path
    copies = [run / f"config{s}" for s in (".toml", ".json") if (run / f"config{s}").is_file()]
    return name, None, (copies[0] if copies else run / "config.toml")


def cmd_learn(args) -> None:
    import difflib
    run = run_folder(args.run)
    plan = load_plan(run)
    record = run / "learn.json"
    stored = read_json(record).get("into", "") if record.is_file() else ""
    if args.into and (args.diff or args.apply) and stored and slug(args.into) != slug(stored):
        fail(f"the proposal was copied from {stored!r}. To start one from {args.into!r}, run "
             f'`learn "{run}" --into "{args.into}"` first.')
    name, target, base = learn_target(run, plan, args.into)
    proposed = run / f"config.proposed{base.suffix}"
    if args.as_name and not args.apply:
        fail("--as goes with --apply: the user approves the diff first")
    if args.apply:
        if not proposed.is_file():
            fail("no proposed config: run `learn` first, edit the proposed file, then `learn --diff`")
        text = proposed.read_text(encoding="utf-8")
        if args.as_name:
            new_name = one_line(args.as_name)
            if not new_name or slug(new_name) == slug(name):
                fail(f"--as needs a new name; {name!r} is the config the edits came from")
            if saved_config(new_name):
                fail(f"a saved config named {new_name!r} already exists; pick another name")
            text = with_top_keys(text, proposed.suffix, {"name": new_name, "based_on": name})
        problems = check_config(parse_config(text, proposed.suffix, str(proposed)))
        if problems:
            fail("the proposed config has problems; fix them first: " + "; ".join(problems))
        before = base.read_text(encoding="utf-8")
        if args.as_name:
            saved = write_saved_config(new_name, text, proposed.suffix, None, str(run),
                                       f"made by learn from {name}: {one_line(args.note)}")
            print(f"saved {saved}, a copy of {name!r} with {changed_lines(before, text)} lines changed. {name!r} "
                  f"stays as it was. Runs of {new_name!r} skip what {name!r}'s runs checked; `--fresh` drops "
                  "those skips.")
        else:
            saved = write_saved_config(name, text, proposed.suffix, target, str(run), one_line(args.note))
            print(f"saved {saved} ({changed_lines(before, text)} lines changed)"
                  + (". The old version is in configs/history/" if target else "")
                  + ". The next run of this search uses it.")
        proposed.unlink()
        if record.is_file():
            record.unlink()
        return
    if args.diff:
        if not proposed.is_file():
            fail("no proposed config: run `learn` first")
        before = base.read_text(encoding="utf-8").splitlines()
        after = proposed.read_text(encoding="utf-8").splitlines()
        diff = list(difflib.unified_diff(before, after, f"{base.name} (now)", f"{proposed.name} (proposed)", n=1,
                                         lineterm=""))
        print("```diff\n" + ("\n".join(diff) if diff else "(no changes yet)") + "\n```")
        problems = check_config(load_config(proposed))
        print("The proposed config has problems: " + "; ".join(problems) if problems else
              "The proposed config reads correctly.")
        if diff and not problems:
            print(f"Show the user this diff. Only on their yes, save it into {name!r} with "
                  f'`learn "{run}" --apply --note "what changed and why"`, or as a new copy with '
                  f'`learn "{run}" --apply --as NEW-NAME --note "..."`, whichever the user chose.')
        return
    rows = read_rows(run / "rate-me.csv") if (run / "rate-me.csv").is_file() else []
    rated = [(r, verdict_of(r)) for r in rows if verdict_of(r) in ("fit", "not")]
    if not rated:
        fail("no rows rated yet: run `rate` first")
    groups = (
        ("Missed leads (the agents said no; you said fit): a core criterion or deal-breaker may be too strict, or a "
         "keyword missing. A good one can join example_leads.",
         [(r, v) for r, v in rated if r["decision"] == "no" and v == "fit"]),
        ("Wrong yes calls (the agents said yes; you said not a fit): each can join counter_examples with your why, "
         "and may show a missing core criterion, deal-breaker or minus signal.",
         [(r, v) for r, v in rated if r["decision"] == "yes" and v == "not"]),
        ("Fits you confirmed: the clearest can join example_leads.",
         [(r, v) for r, v in rated if r["decision"] == "yes" and v == "fit"]),
    )
    for title, group in groups:
        if not group:
            continue
        print(f"{title}")
        for r, _ in group:
            print(f"- {r['name']} ({r.get('website') or 'no website'}, {level_name(plan, r['confidence'])}): "
                  f"you said {r.get('why') or 'no reason given'}; the agents said {r['reason']}")
        print()
    restart = args.into and slug(args.into) != slug(stored or plan["name"])
    if restart or not proposed.is_file():
        for old in run.glob("config.proposed.*"):
            old.unlink()
        shutil.copyfile(base, proposed)
        write_json(record, {"into": name})
        print(f"Proposed config: {proposed}, a copy of {base}"
              + ("" if target else ": this search has no saved config yet, so the run's own") + ".")
    else:
        print(f"Proposed config: {proposed}, kept from before (it changes {name!r}).")
    others = [n for n in saved_names() if n != slug(name)]
    print(f"Ask the user which config these edits are for: {name!r} (this one), "
          + (f"another saved one ({', '.join(others)}: `learn \"{run}\" --into NAME` starts the proposal from it), "
             if others else "")
          + "or a new copy, saved at the end with `--apply --as NEW-NAME`: the original stays as it is, and the "
          "copy's runs skip what the original's runs checked.")
    print("Then edit the proposed file with the changes these ratings support, smallest first: a counter-example or "
          "example lead before a new criterion, a minus signal before a deal-breaker. Run `learn --diff`, show the "
          "user the diff, and apply it only on their yes.")


def write_readme(run: Path) -> None:
    """RUN/README.md: the four files the user keeps from a run, and where each is. Rewritten at init, finalize and
    link, so the dashboard's link in it is the current one."""
    plan = read_json(run / "plan.json")
    state = read_json(run / "state.json") if (run / "state.json").is_file() else {}
    name = plan.get("name") or run.name
    config = run_config_file(run)
    saved = plan.get("saved_config") or ""
    dashboard = state.get("dashboard") or ""
    lines = [
        f"# {name}: a lead search run",
        "",
        f"Run `{run_id_of(run, plan)}` of the search \"{name}\" (config `{config_id_of(run, plan)}`), started "
        f"{plan.get('created', '')}.",
        "",
        "## The four files to keep",
        "",
        "| File | What it is | Where |",
        "| --- | --- | --- |",
        f"| The config | The search: your business, what a lead is, where to look. Run it again, or start a new "
        f"search from it. | `{config.name if config else 'config.toml'}` in this folder; the saved copy, which the "
        f"next run of \"{name}\" uses, is `{saved or 'not saved'}` |",
        "| The dashboard | The leads on a map and in a table, and how the run went. Set a status and notes on each "
        "business there; they are copied into the workbook. | "
        + (f"[{dashboard}]({dashboard})" if dashboard else "none yet: ask Claude to make the run's dashboard") + " |",
        "| The workbook | `leads.xlsx`: the yes leads with status and notes columns to work from, every business "
        "checked, the conflicts and the run's numbers. | this folder, built when the run is finalized |",
        "| The lead list | `leads-final.csv`: one row per business (or per location), yes and no, with the pages "
        "each decision rests on. Opens in any spreadsheet or tool. | this folder, built when the run is finalized |",
        "",
        "Copy any of them wherever you like; this folder keeps the originals until you discard the run. The "
        "dashboard is a Claude artifact in your account: it starts private to you, and anyone you share it with "
        "sees every lead on it.",
        "",
        "## The rest of this folder",
        "",
        "- `leads.csv`: every decision as the agents made it, before duplicates were merged",
        "- `actions.csv`: every search, page read and decision, by agent",
        "- `summary.md`: the run's numbers and the open conflicts, once it is finalized",
        "- `notes.csv`: your status and notes, kept across every rebuild of the workbook",
        "- `dashboard/`: the data the dashboard shows, rebuilt as the run goes",
        "",
        f"To run this search again, ask Claude to run \"{name}\" again: for new leads, starting fresh, or to "
        "check these leads again.",
    ]
    (run / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_link(args) -> None:
    run = run_folder(args.run)
    with editing(run) as state:
        state["dashboard"] = one_line(args.dashboard)
    write_readme(run)
    print(f"dashboard linked to {run}: {args.dashboard}")


def cmd_runs(args) -> None:
    base = Path(os.path.expanduser(args.dir)).resolve() if args.dir else home() / "runs"
    folders = sorted((p for p in base.iterdir() if (p / "plan.json").is_file()), reverse=True) if base.is_dir() else []
    if not folders:
        print(f"no runs kept in {base}")
        return
    print(f"Runs kept in {base}:")
    print()
    print("| Run | Name | Yes | Checked | Finalized | Dashboard |")
    print("| --- | --- | --- | --- | --- | --- |")
    for folder in folders:
        plan = read_json(folder / "plan.json")
        state = read_json(folder / "state.json") if (folder / "state.json").is_file() else {}
        checked = sum(1 for e in state.get("keys", {}).values()
                      if any(w not in ("customer", "earlier run") for w, _ in e["decisions"]))
        print(f"| {folder.name} | {cell(plan.get('name'))} | {len(state.get('yes_keys', []))} | {checked} | "
              f"{'yes' if (folder / 'leads-final.csv').is_file() else 'no'} | {state.get('dashboard') or '-'} |")


def cmd_discard(args) -> None:
    run = run_folder(args.run)
    files = [p for p in run.rglob("*") if p.is_file()]
    decisions = len(read_rows(run / "leads.csv"))
    if not args.confirm:
        print(f"This deletes {run}: {len(files)} files, {decisions} recorded decisions, the workbook if made. "
              "The dashboard is a separate artifact and stays. Run again with --confirm once the user has said to.")
        return
    shutil.rmtree(run)
    mark_active(run)
    print(f"deleted {run}")


def cmd_save_config(args) -> None:
    source = config_arg(args.config)
    text = source.read_text(encoding="utf-8")
    cfg = parse_config(text, source.suffix.lower(), str(source))
    name = one_line(args.name) or one_line(cfg.get("name")) or source.stem
    if one_line(cfg.get("name")) != name:
        text = with_top_keys(text, source.suffix.lower(), {"name": name})
    existing = saved_config(name)
    if existing and existing.resolve() == source:
        print(f"already saved: {source}")
        return
    target = write_saved_config(name, text, source.suffix.lower(), existing, str(source), "save-config")
    print(f"saved: {target}" + (" (the version it replaced is in configs/history/)" if existing else ""))


def cmd_configs(args) -> None:
    names = saved_names()
    if not names:
        print(f"no saved configs in {configs_dir()}")
        return
    for stem in names:
        path = saved_config(stem)
        based_on = one_line(quiet_config(path).get("based_on"))
        print(f"{path}" + (f" (a copy of {based_on})" if based_on else ""))


# ---------------------------------------------------------------- main

def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="leadbook", description="The run folder and agent manager behind lead-finder.")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name, func, help_text, *run_args):
        p = sub.add_parser(name, help=help_text)
        for a in run_args:
            p.add_argument(a)
        p.set_defaults(func=func)
        return p

    p = command("init", cmd_init, "make a run folder from a config", "config")
    p.add_argument("--out", help="run folder (default: a new folder under ~/.claude/lead-finder/runs/)")
    p.add_argument("--pilot", type=int, help="queue only this many slices; `scale` releases the rest")
    p.add_argument("--prior", action="append", metavar="RUN|CSV|auto",
                   help="an earlier run folder or a CSV of leads whose businesses agents skip; auto = every kept "
                        "run of this config's name, and of the configs it was copied from")
    p.add_argument("--fresh", action="store_true",
                   help="skip nothing from earlier runs (current customers are still skipped)")
    p.add_argument("--save", choices=("update",),
                   help="when a saved config of this name differs: save this version over it (the old one goes "
                        "to configs/history/)")
    p.add_argument("--check", action="append", metavar="RUN|CSV|auto",
                   help="rerun check: re-read the businesses these earlier runs decided on, and decide each again "
                        "under this config; auto = every kept run of this search")
    p.add_argument("--decision", choices=("yes", "no"), help="with --check: only businesses decided yes, or no")
    p.add_argument("--levels", help="with --check: only these confidence levels, such as 1-2 or 4,5")
    p.add_argument("--contacts", action="store_true",
                   help="with --check: a contacts rerun. Earlier yes leads still missing a contact page or a request "
                        "form get run.budget.contact_reads reads each for their contacts; each keeps its decision")
    p.add_argument("--save-as", metavar="NAME",
                   help="save this config as a new copy named NAME, based on the one it came from")
    p.add_argument("--browser", choices=BROWSER, help="override run.browser")
    p.add_argument("--slots", help='override run.slots: agents at once (default 20), or "*" to let the run scale them')
    p.add_argument("--browser-slots", help='override run.browser_slots: browser agents at once (default 5), or "*"')
    command("plan", cmd_plan, "print the slices and where each stands", "run")
    p = command("next", cmd_next, "the agents to launch now", "run")
    p.add_argument("--json", action="store_true")
    p.add_argument("--wave", action="store_true", help="for a lead-manager agent: launch in the foreground, in waves")
    command("manager", cmd_manager, "what to launch for a run whose loop a lead-manager agent runs", "run")
    p = command("scale", cmd_scale, "release held slices, or change the slots", "run")
    p.add_argument("--slices", help="how many held slices to release, or all (the default)")
    p.add_argument("--slots", help='agents at once, or "*" to let the run scale them up to 20')
    p.add_argument("--browser-slots", help='browser agents at once, or "*" to follow the waiting pages up to 5')
    p.add_argument("--browser", choices=BROWSER)
    p.add_argument("--manager", choices=MANAGERS, help="who runs the agent loop from now on: main (the main chat) or "
                                                       "agent (a lead-manager agent, in waves)")
    p = command("extend", cmd_extend, 'add slices to the plan (agents = "*")', "run")
    p.add_argument("--places", action="append", help='places, separated by ";"')
    p.add_argument("--angles", action="append", help='search angles, separated by ";"')
    p.add_argument("--seed", action="append", help='list pages to start from, separated by ";"')
    p.add_argument("--split", choices=SPLITS, help="how to cut them into slices (default grid)")
    p.add_argument("--model", choices=MODELS, help="pin these slices to a model")
    p.add_argument("--effort", choices=EFFORTS, help="pin these slices to an effort")
    command("resume", cmd_resume, "keep going after a check-in", "run")
    p = command("requeue", cmd_requeue, "put a refused launch back, or hand a stuck agent's rest on", "run")
    p.add_argument("--agent", required=True)
    p.add_argument("--reason", default="")
    p = command("brief", cmd_brief, "print one agent's prompt", "run")
    p.add_argument("--agent", required=True)
    p = command("seen", cmd_seen, "list what has been checked", "run")
    p.add_argument("--grep")
    p.add_argument("--limit", type=int, default=300)
    p = command("observe", cmd_observe, "the read hook: what a page read really returned (not for agents)", "run")
    p.add_argument("--agent", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--outcome", required=True, choices=OUTCOMES)
    p.add_argument("--note", default="")
    p = command("tick", cmd_tick, "log one search or fetch, after it ran", "run")
    p.add_argument("--agent", required=True)
    p.add_argument("--kind", required=True, choices=sorted(KINDS))
    p.add_argument("--outcome", required=True, choices=OUTCOMES)
    p.add_argument("--via", choices=MODES, help="the tool family used, when it differs from the agent's mode")
    p.add_argument("--lead", default="", help="the business the page was for, if one")
    p.add_argument("--note", default="")
    p.add_argument("--contact", action="store_true",
                   help="a read for a yes lead's contact page, contact form or request form: up to "
                        "run.budget.contact_reads of these per business don't count against the page reads")
    def lead_flags(p, name_required=True):
        p.add_argument("--agent", required=True)
        p.add_argument("--name", required=name_required, default="")
        p.add_argument("--sources", required=True)
        for field in ("website", "email", "phone", "address", "locations", "contact-name", "contact-title",
                      "contact-page", "contact-form", "request-form", "other-contacts", "locations-total"):
            p.add_argument(f"--{field}", default="")
        p.add_argument("--set", action="append", metavar="COLUMN=VALUE")

    p = command("add", cmd_add, "record one decision", "run")
    lead_flags(p)
    p.add_argument("--decision", required=True, help="yes or no; keep, in a contacts rerun")
    p.add_argument("--confidence", help="1 to 5 (the key in the prompt); a contacts rerun keeps the earlier one")
    p.add_argument("--reason", default="")
    p = command("location", cmd_location, "expand agents: record one other location of the business claimed", "run")
    lead_flags(p, name_required=False)
    p = command("claim", cmd_claim, "take the next business to check or follow, or page to re-read", "run")
    p.add_argument("--agent", required=True)
    p.add_argument("--skip", default="", metavar="WHY",
                   help="a check agent passes on the business it holds without recording it, saying why")
    p = command("done", cmd_done, "mark an agent finished", "run")
    p.add_argument("--agent", required=True)
    p.add_argument("--note", default="")
    p = command("tally", cmd_tally, "the running totals", "run")
    p.add_argument("--json", action="store_true")
    p = command("status", cmd_status, "each agent's state", "run")
    p.add_argument("--all", action="store_true", help="list queued and held slices too")
    p = command("show", cmd_show, "the leads as a table", "run")
    p.add_argument("--yes", action="store_true", help="yes rows only")
    p.add_argument("--raw", action="store_true", help="every decision from leads.csv, not the merged file")
    p.add_argument("--limit", type=int, default=50)
    p = command("usage", cmd_usage, "record a finished agent's tokens and time", "run")
    p.add_argument("--agent", required=True)
    p.add_argument("--tokens", type=int, required=True)
    p.add_argument("--tool-uses", type=int)
    p.add_argument("--duration-ms", type=int)
    for kind in TOKEN_KINDS:
        p.add_argument("--" + kind.replace("_", "-"), type=int, dest=kind,
                       help=f"{kind.replace('_', ' ')} tokens over all the agent's requests (the plugin's stop hook gives them)")
    p.add_argument("--by", choices=("notice", "hook"), default="notice",
                   help="who recorded it: the main chat from a completion notice, or the plugin's stop hook")
    p = command("halt", cmd_halt, "stop every agent at its next step", "run")
    p.add_argument("--reason", default="")
    p = command("finalize", cmd_finalize, "merge duplicates and write the final files", "run")
    p.add_argument("--sample", type=int)
    command("backfill", cmd_backfill, "fill a finished run's contact page, request form, locations total, keys and "
                                      "IDs from its logs, and rebuild its final files", "run")
    p = command("resolve", cmd_resolve, "settle one conflict the user decided, or join two keys of one business",
                "run")
    p.add_argument("--key", required=True)
    p.add_argument("--field")
    p.add_argument("--value")
    p.add_argument("--same-as", metavar="KEY",
                   help="record that --key and KEY are one business: finalize groups --key's rows under KEY")
    p = command("merge", cmd_merge, "fold finalized check reruns into the master run's final list", "master")
    p.add_argument("others", nargs="+", metavar="OTHER_RUN", help="a finalized check or contacts rerun of the master")
    p.add_argument("--dry-run", action="store_true", help="print what the merge would change and write nothing")
    p.add_argument("--again", action="store_true", help="merge a run already merged (merges.json lists them)")
    p = command("join", cmd_join, "put a run in an earlier run's list, its home: one list and one dashboard over both",
                "run")
    p.add_argument("--to", metavar="HOME", help="the run to join, or any run already in its list")
    p.add_argument("--undo", action="store_true", help="take the run out of its home's list again")
    command("combine", cmd_combine, "rebuild a home's combined list and workbook over every run in it", "run")
    p = command("rate", cmd_rate, "record the user's ratings of the sample, or show the next rows to rate", "run")
    p.add_argument("ratings", nargs="*", help='N=fit, N=not or N=unsure, with ": why" after it; "1,4=fit" rates two')
    p.add_argument("--show", action="store_true", help="show the next unrated rows after recording")
    p.add_argument("--count", type=int, default=5, help="how many rows to show (default 5)")
    command("score", cmd_score, "score the rated sample", "run")
    p = command("learn", cmd_learn, "turn the ratings into proposed config edits", "run")
    p.add_argument("--diff", action="store_true", help="show the proposed edits as a diff and check them")
    p.add_argument("--apply", action="store_true", help="save the proposed config, after the user's yes")
    p.add_argument("--note", default="", help="with --apply: what changed and why, for the history log")
    p.add_argument("--into", metavar="NAME", help="start the proposal from this saved config, and save it there")
    p.add_argument("--as", dest="as_name", metavar="NAME",
                   help="with --apply: save the edits as a new config NAME, a copy that keeps the original as it is")
    p = command("link", cmd_link, "keep the dashboard's link with the run", "run")
    p.add_argument("--dashboard", required=True)
    p = command("runs", cmd_runs, "list kept runs")
    p.add_argument("--dir", help="where runs are kept (default: ~/.claude/lead-finder/runs/)")
    p = command("discard", cmd_discard, "delete a run folder the user wants gone", "run")
    p.add_argument("--confirm", action="store_true")
    p = command("save-config", cmd_save_config, "keep a config for next time", "config")
    p.add_argument("--name")
    command("configs", cmd_configs, "list saved configs")

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
