#!/usr/bin/env python3
"""Build a lead-finder run's dashboard data from its run folder, mid-run or finished.

    python3 refresh.py RUN [--out DIR] [--wait SECONDS]

Writes nine files into RUN/dashboard/ (or --out DIR), the datasets the dashboard page reads. A run in a joined list
(`leadbook.py join`) is built as its home: every run in the list, into HOME/dashboard/, whichever of them RUN names.

    leads.csv          one row per location over every run in the list, with its town, county, state, country and
                       point, and each search's decision (decisions), the runs that found it (seen_in_runs) and the
                       newest find (last_found_at)
    places.json        the map's boundaries: each country holding a lead, all its states or provinces, and the
                       counties of every state holding one, in lon/lat GeoJSON
    agents.csv         each agent launched: slice, model and effort, budget used, results, tokens
    run.csv            one row per run in the list, oldest first: config, times, slots, budgets, the browser queue,
                       live, ended or final (final only once every run in the list is over and finalized), its role
                       (home or member) and when it joined
    slot_history.csv   the slot limits as they changed
    activity.csv       searches, page reads, refusals and decisions in each 30-second step
    prices.csv         the price per million tokens of each model the run used and counted tokens for, from
                       ../assets/prices.csv; a model with no price there is named on stderr and left unpriced
    browser_pages.csv  what happened to the pages sent to the browser
    browser_queue.csv  pages sent to the browser in each 30-second step

Every file but places.json and prices.csv carries run_id; times stay seconds from that run's own start.

and fingerprint.json: a SHA-256 of each file and one over all of them, so a caller can tell nothing changed.

It prints one line: `CHANGED DIR` or `UNCHANGED DIR`. With --wait N it first waits until the inputs of any run in the
list change (leads.csv, actions.csv, state.json, leads-final.csv, and the home's joined.json) or N seconds pass, and
after the build prints `RUN OVER DIR` once every run has ended; a list already over is built at once, with no wait. It
only reads the run folders, and writes only into the output folder. A run that kept a dashboard of its own before it
joined is named once on stderr: that dashboard is no longer updated.

Mid-run there is no leads-final.csv: the one-row-per-business list is merged in memory the way `leadbook.py
finalize` merges it. A column the run folder cannot supply is written empty.

Places come from the shipped public-domain tables in ../assets/geo/ (see its NOTICE.md): a US address is placed by
its ZIP code, else its town and state; a lead with no address by its agent's search area. Outside the United States
a lead is placed by the state or province its address names, with no point. RUN/places-fix.csv (town, state, lat,
lon), when present, places towns the tables miss.

Python 3.9+, standard library only.
"""
import argparse
import csv
import gzip
import hashlib
import heapq
import io
import json
import math
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS.parent
GEO_DIR = SKILL_DIR / "assets" / "geo"
PRICES = SKILL_DIR / "assets" / "prices.csv"
sys.path.insert(0, str(SCRIPTS))
import leadbook  # noqa: E402  (read-only use: its merge, keys and address parsing)

EXIT_BAD = 2
STEP = 30  # seconds per row of activity.csv and browser_queue.csv

# The columns of each file, in order: the page reads them by name.
LEADS_COLUMNS = ["id", "run_id", "config", "found_at", "name", "website", "decision", "level", "method", "found_by",
                 "model_effort", "agent_kind", "search_area", "search_store_type", "minute", "times_found",
                 "has_email", "has_phone", "has_contact", "locations", "city", "county", "state", "country", "zip",
                 "location_from", "lat", "lon", "store_type", "email", "phone", "contact", "reason", "contact_page",
                 "contact_form", "request_form", "locations_total", "other_contacts", "business_key", "location_key",
                 "found_via", "location_of", "config_id", "decisions", "seen_in_runs", "last_found_at", "sources"]
CALL_COLUMNS = ["calls: leadbook tick", "calls: leadbook seen", "calls: web search", "calls: web fetch",
                "calls: leadbook add", "calls: leadbook claim", "calls: browser navigate", "calls: browser page text",
                "calls: leadbook brief", "calls: leadbook done", "calls: handback", "calls: tool search",
                "calls: browser open tab", "calls: other shell", "calls: read page", "calls: tabs close",
                "calls: find", "calls: other"]
AGENT_COLUMNS = ["run_id", "agent", "kind", "profile", "status", "place", "launched_s", "finished_s", "minutes",
                 "searches", "reads", "web_search", "web_fetch", "browser_reads", "budget_searches", "budget_reads",
                 "budget_used_pct", "stopped", "checked", "yes", "no", "failed_steps", "note", "store_type", "model",
                 "turns", "input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens", "total_tokens",
                 "context_at_end", "tool_calls"] + CALL_COLUMNS
RUN_COLUMNS = ["run_id", "config", "config_hash", "search", "started", "finished", "snapshot", "minutes", "slots",
               "browser_slots_at_start", "browser_slots_now", "slices_planned", "slices_waiting", "businesses_checked",
               "budget_searches", "budget_reads", "budget_yes", "browser_budget_reads", "check_in_minutes",
               "check_in_tokens", "rate_limit_at_s", "pages_for_browser", "browser_read_ok", "browser_refused_again",
               "browser_reading_now", "browser_waiting", "state", "state_note", "area_searched", "role", "joined_at"]
ACTIVITY_COLUMNS = ["run_id", "t_s", "minute", "searches", "reads_ok", "reads_refused", "rate_limited", "yes", "no",
                    "browser_reads"]
SLOT_COLUMNS = ["run_id", "t_s", "slots", "browser_slots"]
PAGES_COLUMNS = ["run_id", "outcome", "pages", "state"]
QUEUE_COLUMNS = ["run_id", "t_s", "minute", "queued"]
PRICE_COLUMNS = ["model", "input", "cache_write", "cache_read", "output", "source"]
FILES = ["leads.csv", "places.json", "agents.csv", "run.csv", "slot_history.csv", "activity.csv", "prices.csv",
         "browser_pages.csv", "browser_queue.csv"]
INPUTS = ["leads.csv", "actions.csv", "state.json", "leads-final.csv"]

LIVE_NOTE = ("Live numbers: the run is still going. Businesses are merged the way finalize merges them, and "
             "conflicting answers are not settled yet. Totals can change until the run is finalized.")
FINAL_NOTE = ("Final numbers: one row per business from the run's final leads file, after its merge. Where agents "
              "disagreed, the file keeps one answer and notes the conflict.")
ENDED_NOTE = ("The run has ended but is not finalized yet: businesses are merged the way finalize merges them, and "
              "conflicting answers are not settled yet.")
WAITING_NOTE = ("This run is over and finalized. The joined list is final once every run in it is over and finalized; "
                "until then its rows can still change.")
OUTCOME_LABELS = {"ok": "read", "blocked": "blocked again", "empty": "empty page", "failed": "failed",
                  "limited": "rate limited", "": "not logged"}
BROWSER_TOOL = leadbook.TOOL_NAMES["browser"]["fetch"]


def fail(message: str) -> None:
    print(f"refresh: {message}", file=sys.stderr)
    sys.exit(EXIT_BAD)


def note(message: str) -> None:
    print(f"refresh: note: {message}", file=sys.stderr)


PLAN_KEYS = ("one_row_per", "slices")  # what merging and placing need from plan.json


def damaged(folder: Path, why: str) -> str:
    return f"{folder}: run folder looks older or damaged: {why}"


# ---------------------------------------------------------------- reading a run that agents are writing

def read_csv_text(path: Path) -> list:
    """Rows of a CSV that agents may be appending to: a last line without its newline is half-written, so it is
    left out, and so is any row whose field count is off."""
    if not path.is_file():
        return []
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    if text and not text.endswith("\n"):
        text = text[:text.rfind("\n") + 1]
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if not header:
        return []
    out = []
    for values in reader:
        if len(values) == len(header):
            out.append(dict(zip(header, values)))
    return out


def read_json_file(path: Path, default=None):
    """A JSON file leadbook writes whole (write then rename); a read that races a writer tries again."""
    for _ in range(5):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except (json.JSONDecodeError, UnicodeDecodeError):
            time.sleep(0.05)
    fail(f"{path} is not valid JSON. If agents are writing to the run, run refresh again in a moment.")


def parse_time(text):
    return leadbook.parse_time(text) if text else None


def iso_z(moment) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if moment else ""


def iso_offset(moment) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds") if moment else ""


def num(value) -> str:
    """A number as the page reads it: an int without a decimal point, a float rounded."""
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(round(value, 4))
    return str(value)


# ---------------------------------------------------------------- town names

STATE_CODES = dict(leadbook.STATE_NAMES)  # lower-case name -> code
STATE_CODES.update({"puerto rico": "pr", "guam": "gu", "american samoa": "as", "united states virgin islands": "vi",
                    "us virgin islands": "vi", "virgin islands": "vi", "northern mariana islands": "mp",
                    "commonwealth of the northern mariana islands": "mp"})
CANADA_CODES = {"ab", "bc", "mb", "nb", "nl", "ns", "on", "pe", "qc", "sk", "nt", "nu", "yt"}
US_CODES = {c for c in STATE_CODES.values() if c not in CANADA_CODES}
COUNTRY_ALIASES = {"usa": "United States", "us": "United States", "u s": "United States", "u s a": "United States",
                   "united states": "United States", "united states of america": "United States",
                   "america": "United States", "uk": "United Kingdom", "u k": "United Kingdom",
                   "great britain": "United Kingdom", "england": "United Kingdom", "scotland": "United Kingdom",
                   "wales": "United Kingdom", "northern ireland": "United Kingdom"}
WORD_FORMS = {"saint": "st", "sainte": "ste", "mount": "mt", "fort": "ft", "and": "", "the": ""}
TOWN_NOISE = re.compile(r"^(downtown|rural|outside( of)?|near|greater|central|metro|city of|town of|village of|"
                        r"borough of|township of)\s+", re.I)
TOWN_TAIL = re.compile(r"\s+(area|region|metro( area)?|township|twp\.?|city limits)$", re.I)


def fold(text: str) -> str:
    """Lower case, accents and punctuation off: 'Cañon City' and 'Canon city' read the same."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower().replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.replace("'", "").replace("’", "")).split())


def town_key(name: str) -> str:
    """One key per town however it is written: 'St. Paul', 'Saint Paul' and 'StPaul'; 'De Kalb' and 'DeKalb';
    'Mt. Vernon' and 'Mount Vernon'."""
    return "".join(WORD_FORMS.get(w, w) for w in fold(name).split())


def tidy_town(text: str) -> str:
    """A town as agents write it, cut to the town: 'downtown X', 'X area', 'X and Y' (the first), 'X / Y'."""
    t = re.sub(r"\([^)]*\)?", " ", text or "").strip(" ,.;")
    t = re.split(r"\s+(?:and|&|or)\s+|\s*/\s*|\s*;\s*", t, maxsplit=1)[0]
    for _ in range(2):
        t = TOWN_NOISE.sub("", t).strip()
        t = TOWN_TAIL.sub("", t).strip()
    return t


def zip_of(address: str) -> str:
    """The US ZIP code an address ends with, or ''."""
    hits = re.findall(r"\b(\d{5})(?:-\d{4})?\b", address or "")
    return hits[-1] if hits else ""


def ascii_text(text: str) -> str:
    """Accents off ('Cañon City' is 'Canon City'), so leadbook's address parser, which reads a to z only, keeps them."""
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))


def original_text(address: str, folded: str) -> str:
    """The words of `folded` (from leadbook.place_of) as the address writes them, with their capitals."""
    words = folded.split()
    if not words:
        return ""
    pattern = r"[\W_]*".join(re.escape(w) for w in words)
    plain = unicodedata.normalize("NFKD", address or "")
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    m = re.search(rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])", plain, re.I)
    if m:
        return m.group(0).strip()
    return " ".join(w if any(ch.isupper() for ch in w) else w.capitalize() for w in folded.split())


# ---------------------------------------------------------------- geography

def open_text(path: Path) -> str:
    data = path.read_bytes()
    return gzip.decompress(data).decode("utf-8") if path.suffix == ".gz" else data.decode("utf-8")


class Topology:
    """A TopoJSON topology: arcs decoded to lon/lat once, rings built from them on demand."""

    def __init__(self, data: dict):
        self.objects = data["objects"]
        tf = data.get("transform")
        self.arcs = []
        for arc in data["arcs"]:
            if tf:
                (sx, sy), (tx, ty) = tf["scale"], tf["translate"]
                x = y = 0
                pts = []
                for dx, dy in arc:
                    x += dx
                    y += dy
                    pts.append((x * sx + tx, y * sy + ty))
            else:
                pts = [(p[0], p[1]) for p in arc]
            self.arcs.append(pts)

    def ring(self, refs: list, arcs=None) -> list:
        arcs = arcs if arcs is not None else self.arcs
        out = []
        for ref in refs:
            pts = arcs[ref] if ref >= 0 else arcs[~ref][::-1]
            out.extend(pts if not out else pts[1:])
        return out

    @staticmethod
    def polygons(geom: dict) -> list:
        """A geometry's polygons as lists of rings of arc references."""
        if geom.get("type") == "Polygon":
            return [geom["arcs"]]
        if geom.get("type") == "MultiPolygon":
            return geom["arcs"]
        return []


class Area:
    """One boundary: its name, kind and full-resolution rings for the point-in-polygon test."""

    def __init__(self, topo: Topology, geom: dict, name: str, kind: str, props: dict):
        self.topo, self.geom, self.name, self.kind, self.props = topo, geom, name, kind, props
        self.polys = [[topo.ring(r) for r in poly] for poly in Topology.polygons(geom)]
        pts = [p for poly in self.polys for ring in poly for p in ring]
        self.box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                    max(p[1] for p in pts)) if pts else (0, 0, -1, -1)

    def contains(self, lon: float, lat: float) -> bool:
        x0, y0, x1, y1 = self.box
        if not (x0 - 1e-9 <= lon <= x1 + 1e-9 and y0 - 1e-9 <= lat <= y1 + 1e-9):
            return False
        inside = False
        for poly in self.polys:
            for ring in poly:  # even-odd over every ring: a hole flips it back
                j = len(ring) - 1
                for i in range(len(ring)):
                    xi, yi = ring[i]
                    xj, yj = ring[j]
                    if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                        inside = not inside
                    j = i
        return inside


# A point on a shoreline or a border can miss every outline: try it nudged a little (about 3, 6 and 11 km) in
# eight directions before calling it unplaced.
NUDGES = [(r * math.cos(i * math.pi / 4), r * math.sin(i * math.pi / 4)) for r in (0.03, 0.06, 0.1) for i in range(8)]


def find_area(areas: list, lon: float, lat: float):
    for a in areas:
        if a.contains(lon, lat):
            return a
    for dx, dy in NUDGES:
        for a in areas:
            if a.contains(lon + dx, lat + dy):
                return a
    return None


class Geo:
    """The shipped boundaries and town tables (assets/geo, built by build_geo.py), loaded when first needed."""

    def __init__(self, folder: Path = GEO_DIR):
        self.folder = folder
        index = folder / "index.json"
        if not index.is_file():
            fail(f"the geography tables are missing ({index}). Reinstall the skill, or rebuild them with "
                 f"`python3 {folder / 'build_geo.py'}`.")
        self.index = json.loads(index.read_text(encoding="utf-8"))
        self._layers, self._towns, self._postcodes = {}, {}, {}
        self._assign_cache = {}

    # -- boundaries
    def layer(self, name: str) -> dict:
        """{'topo': Topology, 'areas': [Area], 'spec': ...} for countries, us (states and counties) or admin1."""
        if name not in self._layers:
            spec = self.index["layers"][name]
            topo = Topology(json.loads(open_text(self.folder / spec["file"])))
            self._layers[name] = {"topo": topo, "spec": spec}
        return self._layers[name]

    def areas(self, layer: str, obj: str) -> list:
        lay = self.layer(layer)
        key = f"areas:{obj}"
        if key not in lay:
            out = []
            for g in lay["topo"].objects[obj]["geometries"]:
                p = g.get("properties") or {}
                out.append(Area(lay["topo"], g, p.get("name", ""), p.get("kind", ""), {**p, "id": g.get("id")}))
            lay[key] = out
        return lay[key]

    def countries(self) -> list:
        return self.areas("countries", "countries")

    def admin1(self, country: str) -> list:
        """The states or provinces of a country: the US from the Census counties file, others from Natural Earth."""
        if country == "United States":
            return self.areas("us", "states")
        lay = self.layer("admin1")
        if "by_country" not in lay:
            by = {}
            for a in self.areas("admin1", "admin1"):
                by.setdefault(a.props.get("country", ""), []).append(a)
            lay["by_country"] = by
        return lay["by_country"].get(country, [])

    def counties(self, country: str, state: str) -> list:
        if country != "United States":
            return []
        lay = self.layer("us")
        if "by_state" not in lay:
            fips = {a.props["id"]: a.name for a in self.areas("us", "states")}
            by = {}
            for a in self.areas("us", "counties"):
                by.setdefault(fips.get(str(a.props["id"])[:2], ""), []).append(a)
            lay["by_state"] = by
        return lay["by_state"].get(state, [])

    def assign(self, lon: float, lat: float) -> tuple:
        """(country, state or province, county) a point falls in; '' for each level it misses."""
        key = (round(lon, 5), round(lat, 5))
        if key not in self._assign_cache:
            c = find_area(self.countries(), lon, lat)
            if not c:
                # off every country outline even nudged (a point in the water): the US states may still hold it
                s = find_area(self.admin1("United States"), lon, lat)
                c_name = "United States" if s else ""
            else:
                c_name = c.name
                s = find_area(self.admin1(c_name), lon, lat)
            k = find_area(self.counties(c_name, s.name), lon, lat) if s else None
            self._assign_cache[key] = (c_name, s.name if s else "", k.name if k else "")
        return self._assign_cache[key]

    # -- names
    def state_name(self, code: str) -> str:
        """A US state's name from its two-letter code."""
        lay = self.layer("us")
        if "names" not in lay:
            lay["names"] = {STATE_CODES.get(a.name.lower(), ""): a.name for a in self.areas("us", "states")}
        return lay["names"].get((code or "").lower(), "")

    def admin1_names(self) -> dict:
        """fold(name or postal code) -> [(country, name)] over the states and provinces outside the US."""
        lay = self.layer("admin1")
        if "names" not in lay:
            names = {}
            for a in self.areas("admin1", "admin1"):
                for label in [a.name] + list(a.props.get("alt") or []):
                    names.setdefault(fold(label), []).append((a.props.get("country", ""), a.name))
                for code in a.props.get("codes") or []:
                    names.setdefault(f"code:{a.props.get('country', '')}:{code.lower()}", []).append(
                        (a.props.get("country", ""), a.name))
            lay["names"] = names
        return lay["names"]

    def country_names(self) -> dict:
        lay = self.layer("countries")
        if "names" not in lay:
            names = {fold(a.name): a.name for a in self.countries()}
            for alias, name in COUNTRY_ALIASES.items():
                names.setdefault(alias, name)
            lay["names"] = names
        return lay["names"]

    # -- towns
    def towns(self, country: str) -> dict:
        """{(state code, town key): (lat, lon)} for a country with a town table, else {}."""
        if country not in self._towns:
            spec = self.index.get("towns", {}).get(country)
            table = {}
            if spec:
                for line in open_text(self.folder / spec["file"]).splitlines():
                    parts = line.split("\t")
                    if len(parts) >= 4:
                        k = (parts[0].lower(), town_key(parts[1]))
                        table.setdefault(k, (float(parts[2]), float(parts[3])))
            self._towns[country] = table
        return self._towns[country]

    def postcodes(self, country: str) -> dict:
        if country not in self._postcodes:
            spec = self.index.get("postcodes", {}).get(country)
            table = {}
            if spec:
                for line in open_text(self.folder / spec["file"]).splitlines():
                    parts = line.split("\t")
                    if len(parts) >= 3:
                        table[parts[0]] = (float(parts[1]), float(parts[2]))
            self._postcodes[country] = table
        return self._postcodes[country]

    def town_states(self, country: str, key: str) -> list:
        """The states that have a town of this key."""
        lay = self._towns.get(("by_key", country))
        if lay is None:
            lay = {}
            for (st, k) in self.towns(country):
                lay.setdefault(k, []).append(st)
            self._towns[("by_key", country)] = lay
        return lay.get(key, [])


class Locator:
    """Places a lead: a point from its ZIP code or its town (US), then the areas the point falls in; outside the US
    the state or province its address names, with no point. Results are cached per (town, state, ZIP)."""

    def __init__(self, geo: Geo, fixes: dict = None, home_states: list = None):
        self.geo = geo
        self.fixes = fixes or {}
        self.home_states = home_states or []
        self.cache = {}

    def point(self, town: str, code: str, zipcode: str):
        """(lat, lon, how) for a US town, state code and ZIP code, or None. The ZIP code goes first, unless it falls
        outside the state given; then the town's name in its state (or, with no state, in the run's home states,
        else the one state that has a town of that name)."""
        key = town_key(tidy_town(town))
        code = (code or "").lower()
        for k in (key, re.sub(r"(township|twp|city|village|town)$", "", key)):
            hit = self.fixes.get((k, code)) or self.fixes.get((k, ""))
            if not hit and not code:
                hit = next((v for (fk, _), v in self.fixes.items() if fk == k), None)
            if k and hit:
                return hit[0], hit[1], "fix"
        if zipcode:
            p = self.geo.postcodes("United States").get(zipcode)
            if p and (not code or self.geo.assign(p[1], p[0])[1] == self.geo.state_name(code)):
                return p[0], p[1], "zip"
        towns = self.geo.towns("United States")
        variants = [key] if key else []
        for tail in ("township", "twp", "city", "village", "town", "county"):
            if key.endswith(tail) and len(key) > len(tail) + 2:
                variants.append(key[:-len(tail)])
        states = [code] if code else []
        if not code:
            for k in variants:
                found = self.geo.town_states("United States", k)
                ranked = [s for s in self.home_states if s in found]
                states += ranked[:1] or (found if len(found) == 1 else [])
                if states:
                    break
        for st in states:
            for k in variants:
                if (st, k) in towns:
                    lat, lon = towns[(st, k)]
                    return lat, lon, "town"
        return None

    def named_place(self, address: str, state_text: str) -> tuple:
        """(country, state) an address names outside the US (or a US state named with no town found), else ('', '').
        Matches the address's parts against countries and the states and provinces of the shipped admin-1 table."""
        parts = [fold(re.sub(leadbook.POSTAL, " ", p)) for p in re.sub(r"\([^)]*\)?", " ", address or "").split(",")]
        parts = [p for p in parts if p]
        countries = self.geo.country_names()
        country = next((countries[p] for p in reversed(parts) if p in countries), "")
        names = self.geo.admin1_names()
        candidates = []
        for p in reversed(parts):
            words = p.split()
            for n in range(len(words), 0, -1):  # the longest run of words that names a state or province
                for i in range(len(words) - n + 1):
                    phrase = " ".join(words[i:i + n])
                    if len(phrase) >= 4:
                        candidates += names.get(phrase, [])
                    if country and n == 1 and len(phrase) <= 4:
                        candidates += names.get(f"code:{country}:{phrase}", [])
                if candidates:
                    break
            if candidates:
                break
        st = (state_text or "").lower()
        if not candidates and st in CANADA_CODES:
            candidates = names.get(f"code:Canada:{st}", [])
        if country:
            candidates = [c for c in candidates if c[0] == country]
        if len({c for c in candidates}) == 1:
            return candidates[0]
        return country, ""

    def named_country(self, address: str) -> tuple:
        """The country an address's last part names ('..., Canada'; a US state's name is a state), and the address
        without that part; ('', address) when it names none."""
        parts = (address or "").split(",")
        last = fold(re.sub(leadbook.POSTAL, " ", parts[-1]))
        hit = self.geo.country_names().get(last)
        if hit and (last not in STATE_CODES or len(parts) > 2 and fold(parts[-2]) in STATE_CODES):
            return hit, ",".join(parts[:-1]) if hit != "United States" else address
        return "", address

    def locate(self, address: str = "", town: str = "", state: str = "", zipcode: str = "") -> dict:
        """Where a lead is: {city, state, county, country, zip, lat, lon, how}. With an address, the town, state and
        ZIP code are read from it; given separately, they are used as they are. `how` says what
        placed it: zip, town or fix (a point); state (a US state, its town not found); named (a state, province or
        country the text names, no point); off map (a point outside every outline); '' (nothing)."""
        cache_key = (address, town, state, zipcode)
        if cache_key in self.cache:
            return self.cache[cache_key]
        country, rest = self.named_country(address) if address else ("", "")
        if address:
            rest = ascii_text(rest)
            folded_town, st = leadbook.place_of(rest)
            town = original_text(rest, folded_town) if folded_town else ""
            zipcode = zip_of(rest) if country in ("", "United States") else ""
        else:
            st = (state or "").strip().lower()
        st = STATE_CODES.get(st, st)
        if st and st not in STATE_CODES.values():  # a state code or name followed by an agent's note
            st = leadbook.leading_state(st) or st
        if not st and fold(town) in STATE_CODES:  # the text is a state's name alone
            st, town = STATE_CODES[fold(town)], ""
        out = {"city": tidy_town(town), "state": "", "county": "", "country": "", "zip": zipcode, "lat": "",
               "lon": "", "how": ""}
        us = country == "United States" or (not country and (st in US_CODES or (not st and (zipcode or town))))
        if us:
            p = self.point(town, st if st in US_CODES else "", zipcode) if (town or zipcode) else None
            if p:
                c, state_name, county = self.geo.assign(p[1], p[0])
                out.update(lat=round(p[0], 4), lon=round(p[1], 4), country=c, state=state_name, county=county,
                           how=p[2] if c else "off map")
            elif st in US_CODES:
                out.update(country="United States", state=self.geo.state_name(st), how="state" if town else "named")
        if not out["how"] and (country or not us or st):
            c, state_name = self.named_place(address or ", ".join(x for x in (town, state) if x), st)
            if c or state_name:
                words = out["city"].split()
                if len(words) > 1 and words[-1].isupper() and len(words[-1]) <= 4:  # 'Sydney NSW': the code goes
                    out["city"] = " ".join(words[:-1])
                out.update(country=c, state=state_name, how="named")
        self.cache[cache_key] = out
        return out

    def locate_area(self, place: str) -> dict:
        """Where a slice's search area is: 'Town, ST', a town, or a state, province or country."""
        return self.locate(place) if "," in place else self.locate("", place)


def read_fixes(run: Path) -> dict:
    """RUN/places-fix.csv: town, state, lat, lon for towns the tables miss. {(town key, state code): (lat, lon)}."""
    out = {}
    for r in read_csv_text(run / "places-fix.csv"):
        r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
        try:
            lat, lon = float(r.get("lat", "")), float(r.get("lon", ""))
        except ValueError:
            continue
        st = r.get("state", "").lower()
        out[(town_key(tidy_town(r.get("town", ""))), STATE_CODES.get(st, st))] = (lat, lon)
    return out


# ---------------------------------------------------------------- map boundaries for the page

def visvalingam(pts: list) -> list:
    """Each point's effective area (Visvalingam-Whyatt, made monotonic as topojson does); ends are kept always."""
    n = len(pts)
    w = [math.inf] * n
    if n < 3:
        return w
    prev, nxt = list(range(-1, n - 1)), list(range(1, n + 1))
    gone = [False] * n

    def area(i):
        (ax, ay), (bx, by), (cx, cy) = pts[prev[i]], pts[i], pts[nxt[i]]
        return abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)) / 2

    current = [0.0] * n
    heap = []
    for i in range(1, n - 1):
        current[i] = area(i)
        heap.append((current[i], i))
    heapq.heapify(heap)
    top = 0.0
    while heap:
        a, i = heapq.heappop(heap)
        if gone[i] or a != current[i]:
            continue
        top = max(top, a)
        w[i] = top
        gone[i] = True
        p, q = prev[i], nxt[i]
        nxt[p], prev[q] = q, p
        for j in (p, q):
            if 0 < j < n - 1 and not gone[j]:
                current[j] = area(j)
                heapq.heappush(heap, (current[j], j))
    return w


def ring_area(ring: list) -> float:
    """A ring's area on the sphere, in steradians (sign dropped): for comparing parts of one feature."""
    total = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        total += math.radians(x2 - x1) * (2 + math.sin(math.radians(y1)) + math.sin(math.radians(y2)))
    return abs(total) / 2


def join_cut(shapes: list) -> tuple:
    """A topology for a set of shapes (each a list of polygons, each a list of closed rings of point tuples), as
    topojson builds one: a point where the lines meeting it differ between two visits is a junction, rings are cut
    at junctions, and an arc two rings share is kept once (the other ring uses it reversed). Returns (arcs, refs):
    refs[shape][polygon][ring] lists arc references, ~i for arc i reversed."""
    neighbours, junctions = {}, set()
    for polys in shapes:
        for rings in polys:
            for ring in rings:
                pts = ring[:-1]
                n = len(pts)
                for i, p in enumerate(pts):
                    a, b = pts[i - 1], pts[(i + 1) % n]
                    pair = (a, b) if a < b else (b, a)
                    if neighbours.setdefault(p, pair) != pair:
                        junctions.add(p)
    arcs, index = [], {}

    def arc_ref(seq: tuple) -> int:
        if seq in index:
            return index[seq]
        if seq[::-1] in index:
            return ~index[seq[::-1]]
        index[seq] = len(arcs)
        arcs.append(seq)
        return len(arcs) - 1

    def ring_refs(ring):
        pts = list(ring[:-1])
        cuts = [i for i, p in enumerate(pts) if p in junctions]
        if not cuts:  # a ring no other ring touches: one arc, started at its least point so twins dedupe
            k = pts.index(min(pts))
            seq = pts[k:] + pts[:k]
            return [arc_ref(tuple(seq + [seq[0]]))]
        rot = pts[cuts[0]:] + pts[:cuts[0]]
        rot.append(rot[0])
        marks = [i for i, p in enumerate(rot) if p in junctions]
        if marks[-1] != len(rot) - 1:
            marks.append(len(rot) - 1)
        return [arc_ref(tuple(rot[a:b + 1])) for a, b in zip(marks, marks[1:])]

    refs = [[[ring_refs(ring) for ring in rings] for rings in polys] for polys in shapes]
    return arcs, refs


def closed_rings(polys: list) -> list:
    """Polygons with repeated points dropped and every ring closed; rings under 4 points go."""
    out = []
    for poly in polys:
        rings = []
        for ring in poly:
            r = []
            for p in ring:
                if not r or p != r[-1]:
                    r.append(p)
            if r and r[0] != r[-1]:
                r.append(r[0])
            if len(r) >= 4:
                rings.append(r)
        if rings:
            out.append(rings)
    return out


def simplify_areas(areas: list, keep: float, dp: int, min_part: float = 0.0) -> list:
    """GeoJSON geometries for a set of areas, simplified together as topojson would: a topology is built for the set
    (so a border two of them share is one arc, and borders with areas outside the set do not cut it), and every arc
    keeps its `keep` share of points by effective area. Coordinates are rounded to `dp` decimals; rings under 4
    points go, and so do islands smaller than `min_part` of the largest part."""
    if not areas:
        return []
    shapes = [closed_rings(a.polys) for a in areas]
    arcs, refs = join_cut(shapes)
    weights = [visvalingam(arc) for arc in arcs]
    finite = sorted((z for w in weights for z in w if z != math.inf), reverse=True)
    cut = 0.0
    if finite:
        h = keep * (len(finite) - 1)  # d3.quantile of the weights, high to low
        lo = int(math.floor(h))
        cut = finite[lo] if lo + 1 >= len(finite) else finite[lo] + (finite[lo + 1] - finite[lo]) * (h - lo)
    kept = [[p for p, z in zip(arc, w) if z >= cut] for arc, w in zip(arcs, weights)]

    def ring_of(ring_refs):
        out = []
        for ref in ring_refs:
            pts = kept[ref] if ref >= 0 else kept[~ref][::-1]
            for x, y in (pts if not out else pts[1:]):
                q = [round(x, dp), round(y, dp)]
                if not out or q != out[-1]:
                    out.append(q)
        return out

    result = []
    for a, shape_refs in zip(areas, refs):
        polys = []
        for poly in shape_refs:
            rings = [r for r in (ring_of(ring) for ring in poly) if len(r) >= 4]
            if rings:
                polys.append(rings)
        if min_part and len(polys) > 1:
            sizes = [ring_area(p[0]) for p in polys]
            big = max(sizes)
            polys = [p for p, s in zip(polys, sizes) if s >= big * min_part]
        if not polys:
            result.append(None)
        elif len(polys) == 1 and a.geom.get("type") == "Polygon":
            result.append({"type": "Polygon", "coordinates": polys[0]})
        else:
            result.append({"type": "MultiPolygon", "coordinates": polys})
    return result


def place_rows(geo: Geo, leads: list) -> list:
    """places.json rows for the located leads: each country holding one, all its states or provinces, and the
    counties of every state holding one. Ids are paths (country, country/state, country/state/county)."""
    located = [r for r in leads if r["country"]]
    countries = list(dict.fromkeys(r["country"] for r in located))
    draw = geo.index["draw"]
    out = []

    def add(level, parent, areas, spec):
        for a, geom in zip(areas, simplify_areas(areas, spec["keep"], spec["dp"], spec.get("min_part", 0))):
            if geom:
                out.append({"id": (parent + "/" if parent else "") + a.name, "name": a.name, "kind": a.kind,
                            "level": level, "parent": parent, "geometry": geom})

    add(0, "", [a for a in geo.countries() if a.name in countries], draw["countries"])
    for c in countries:
        states = geo.admin1(c)
        if not states:
            continue
        add(1, c, states, draw["states"])
        for s in dict.fromkeys(r["state"] for r in located if r["country"] == c and r["state"]):
            add(2, f"{c}/{s}", geo.counties(c, s), draw["counties"])
    return out


# ---------------------------------------------------------------- the run

class Run:
    """Everything refresh reads from a run folder, read once."""

    def __init__(self, folder: Path):
        self.folder = folder
        if not (folder / "plan.json").is_file():
            fail(f"{folder} is not a lead-finder run folder (no plan.json). Pass the run folder `leadbook.py init` "
                 "printed.")
        self.plan = read_json_file(folder / "plan.json")
        if not isinstance(self.plan, dict):
            fail(damaged(folder, "plan.json is not a JSON object"))
        for key in PLAN_KEYS:
            if key not in self.plan:
                fail(damaged(folder, f"plan.json has no {key}"))
        if self.plan.get("confidence_scale") != "1-5":
            fail(f"{folder} was made by a lead-finder from before the 1 to 5 confidence key; refresh can't read it.")
        self.state = read_json_file(folder / "state.json", {}) or {}
        self.state.setdefault("agents", {})
        self.actions = read_csv_text(folder / "actions.csv")
        self.raw = [r for r in read_csv_text(folder / "leads.csv")
                    if r.get("decision") in ("yes", "no") and r.get("agent") and r.get("checked_at")]
        final = folder / "leads-final.csv"
        leads = folder / "leads.csv"
        self.finalized = final.is_file() and (not leads.is_file() or final.stat().st_mtime >= leads.stat().st_mtime)
        self.run_id = leadbook.run_id_of(folder, self.plan)
        self.config_id = leadbook.config_id_of(folder, self.plan)
        self.started = parse_time(self.plan.get("created")) or self.first_time()
        self.search = leadbook.search_of(self.plan)
        self.role, self.joined_at = "home", ""  # in a joined list, set from the home's joined.json

    def first_time(self):
        times = [parse_time(a.get("time")) for a in self.actions] + [
            parse_time(a.get("launched") or a.get("started")) for a in self.state["agents"].values()]
        times = [t for t in times if t]
        return min(times) if times else datetime.now(timezone.utc)

    def last_time(self):
        """The latest moment the run's files record: the snapshot. Read from the files, not the clock, so a build
        of an unchanged run is the same build."""
        times = [parse_time(a.get("time")) for a in self.actions] + [parse_time(r.get("checked_at")) for r in self.raw]
        for a in self.state["agents"].values():
            times += [parse_time(a.get(k)) for k in ("launched", "started", "last", "finished")]
        times += [parse_time(r.get("queued_at")) for r in self.state.get("retries", [])]
        times += [parse_time((self.state.get("halted") or {}).get("at"))]
        times = [t for t in times if t]
        return max(times) if times else self.started

    def seconds(self, moment) -> float:
        return (moment - self.started).total_seconds() if moment else 0.0

    def working(self) -> list:
        return [k for k, a in self.state["agents"].items() if a.get("status") in leadbook.ACTIVE]

    def ended(self) -> bool:
        """Whether the run is over: finalized, or no agent working and either stopped (halt, target, totals) or with
        nothing left to launch."""
        if self.finalized:
            return True
        if not self.state or self.working():
            return False
        try:
            if leadbook.stop_reason(self.plan, self.state):
                return True
        except (KeyError, TypeError, ValueError):
            pass
        st = self.state
        launched = any(a.get("launched") or a.get("started") for a in st["agents"].values())
        waiting = (st.get("queue") or st.get("held")
                   or (st.get("browser") != "off" and any(r.get("status") == "waiting" for r in st.get("retries", [])))
                   or any(c.get("status") == "waiting" for c in st.get("checks", []))
                   or any(e.get("status") == "waiting" for e in st.get("expands", [])))
        return launched and not waiting and not self.plan.get("run", {}).get("endless")

    def merged(self) -> list:
        """One row per business (or location), as finalize writes it: leads-final.csv once finalized, else merged
        now, in memory, with leadbook's own functions."""
        if self.finalized:
            return read_csv_text(self.folder / "leads-final.csv")
        plan, state, run = self.plan, self.state, self.folder
        extra = plan.get("extra_columns", [])
        keys = plan.get("keys", 1)
        resolutions = read_json_file(run / "resolutions.json", {}) or {}
        filled = read_json_file(run / "backfill.json", {}) or {}
        prior = state.get("prior", {})
        final = []
        for key, group in leadbook.final_groups(plan, self.raw).items():
            merged, _ = leadbook.merge_group(key, group, extra, resolutions.get(key, {}), keys)
            for field, value in filled.get(key, {}).items():
                if not merged.get(field):
                    merged[field] = value
            merged["found_before"] = prior.get(key) or prior.get(leadbook.plan_key(plan, group[0]), "")
            merged["business_key"], own_location = leadbook.keyed_business(key, merged)
            merged["location_key"] = (key if keys >= 2 and plan["one_row_per"] == "location"
                                      and not plan.get("check_run") and leadbook.SPLIT_MARK not in key
                                      else own_location)
            vias = [r.get("found_via") for r in group if r.get("found_via")]
            merged["found_via"] = "search" if "search" in vias or not vias else vias[0]
            merged["location_of"] = (next((r["location_of"] for r in group if r.get("location_of")), "")
                                     if merged["found_via"] == "expand" else "")
            merged["run_id"], merged["config_id"] = self.run_id, self.config_id
            final.append(merged)
        final.sort(key=lambda r: (r["decision"] != "yes", -int(r["confidence"] or 0), r["name"].lower()))
        return final

    def retries(self) -> list:
        if self.finalized and (self.folder / "retries.csv").is_file():
            return read_csv_text(self.folder / "retries.csv")
        return self.state.get("retries", [])

    def same_as(self) -> dict:
        return (read_json_file(self.folder / "resolutions.json", {}) or {}).get(leadbook.SAME_AS) or {}


def home_of(run_dir: Path) -> Path:
    """The home of the list a run is in: the run itself when it joined none."""
    home = leadbook.find_home(run_dir)
    if home is None:
        record = leadbook.joined_of(run_dir)
        fail(f"{run_dir.name} joined {record.get('home')}, which is no longer beside it or at {record.get('path')}. "
             f"Put that run folder back, or take {run_dir.name} out with `leadbook.py join RUN --undo`.")
    return home


def member_runs(home: Path) -> tuple:
    """(every run in the home's list, read, in the order they joined, the home first; the runs whose folders are
    gone). A run that joined none is a list of one."""
    if not leadbook.joined_of(home).get("members"):
        return [Run(home)], []
    runs, missing = [], []
    for entry in leadbook.members_of(home):
        if not entry["folder"]:
            missing.append(entry.get("run", ""))
            continue
        run = Run(entry["folder"])
        run.role = "home" if entry["folder"] == home else "member"
        run.joined_at, run.search = entry.get("joined_at", ""), entry.get("config") or run.search
        runs.append(run)
    return runs, missing


def oldest_first(runs: list) -> list:
    return sorted(runs, key=lambda r: (r.started, runs.index(r)))


def agent_kind(record: dict) -> str:
    if record.get("kind") == "retry":
        return "browser re-read"
    return "browser search" if record.get("mode") == "browser" else "web search"


def agent_area(plan: dict, record: dict) -> tuple:
    """(search area, searched angle) of an agent: its slice's places and angles, or what its job was."""
    kind = record.get("kind")
    if kind == "retry":
        return "(refused pages)", "(refused pages)"
    if kind == "check":
        return "(earlier businesses)", "(earlier businesses)"
    if kind == "expand":
        return "(other locations)", "(other locations)"
    s = leadbook.slice_of(plan, record.get("slice", ""))
    return "; ".join(s.get("places", [])), "; ".join(s.get("angles", []))


def profile_of(plan: dict, record: dict) -> tuple:
    try:
        model, effort = leadbook.agent_profile(record, plan).split("/", 1)
    except (KeyError, ValueError):
        model, effort = record.get("model", ""), record.get("effort", "")
    return model, effort


def budget_number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# ---------------------------------------------------------------- the nine datasets

def price_table() -> list:
    return read_csv_text(PRICES)


def model_id(alias: str, prices: list) -> str:
    """The model ID a model alias ran as, from the price table's alias column; the alias when the table lacks it."""
    for p in prices:
        if alias and alias in [a.strip() for a in (p.get("alias") or "").split(";")] + [p.get("model")]:
            return p["model"]
    return alias


def build_agents(run: Run, prices: list, end_s: float) -> list:
    plan = run.plan
    by_agent = {}
    for a in run.actions:
        by_agent.setdefault(a.get("agent", ""), []).append(a)
    rows = []
    for agent_id, rec in run.state["agents"].items():
        launched = parse_time(rec.get("launched") or rec.get("started"))
        if not launched:
            continue  # queued or held: never launched
        finished = parse_time(rec.get("finished"))
        acts = by_agent.get(agent_id, [])
        steps = [a for a in acts if a.get("kind") in ("search", "fetch")]
        web_search = sum(1 for a in steps if a["kind"] == "search" and a.get("tool") != BROWSER_TOOL)
        web_fetch = sum(1 for a in steps if a["kind"] == "fetch" and a.get("tool") != BROWSER_TOOL)
        browser = sum(1 for a in steps if a.get("tool") == BROWSER_TOOL)
        budget = rec.get("budget") or {}
        b_searches, b_fetches = budget_number(budget.get("searches")), budget_number(budget.get("fetches"))
        searches, fetches = int(rec.get("searches") or 0), int(rec.get("fetches") or 0)
        used = max(searches / b_searches if b_searches else 0, fetches / b_fetches if b_fetches else 0)
        status = rec.get("status", "")
        if status in leadbook.ACTIVE:
            stopped = "working"
        elif b_searches and searches >= b_searches:
            stopped = "hit search limit"
        elif b_fetches and fetches >= b_fetches:
            stopped = "hit read limit"
        else:
            stopped = "stopped early"
        model, effort = profile_of(plan, rec)
        place, angle = agent_area(plan, rec)
        start_s = max(0.0, run.seconds(launched))
        end = run.seconds(finished) if finished else end_s
        tokens = rec.get("tokens")
        kinds = rec.get("token_kinds") if isinstance(rec.get("token_kinds"), dict) else {}
        row = {
            "run_id": run.run_id, "agent": agent_id, "kind": agent_kind(rec), "profile": f"{model} · {effort}",
            "status": "working" if status in leadbook.ACTIVE else status, "place": place,
            "launched_s": num(round(start_s)), "finished_s": num(round(run.seconds(finished))) if finished else "",
            "minutes": num(round(max(0.0, end - start_s) / 60, 2)), "searches": searches, "reads": fetches,
            "web_search": web_search, "web_fetch": web_fetch, "browser_reads": browser,
            "budget_searches": num(b_searches), "budget_reads": num(b_fetches),
            "budget_used_pct": round(used * 100), "stopped": stopped,
            "checked": int(rec.get("yes") or 0) + int(rec.get("no") or 0), "yes": int(rec.get("yes") or 0),
            "no": int(rec.get("no") or 0),
            "failed_steps": sum(1 for a in steps if a.get("outcome") not in ("ok", "")),
            "note": rec.get("note", ""), "store_type": angle, "model": model_id(model, prices),
            # the stop hook (or `usage`) records one token count per agent: its tokens as the tally counts them
            "total_tokens": num(tokens) if tokens else "", "context_at_end": num(tokens) if tokens else "",
            "tool_calls": num(rec.get("tool_uses")) if rec.get("tool_uses") is not None else "",
        }
        # token kinds, summed over the agent's requests by the stop hook; empty for runs from before it kept them
        for kind in TOKEN_KINDS:
            value = kinds.get(kind)
            counted = isinstance(value, (int, float)) and not isinstance(value, bool)
            row[f"{kind}_tokens"] = num(value) if counted else ""
        rows.append(row)
    rows.sort(key=lambda r: (float(r["launched_s"] or 0), r["agent"]))
    return rows


POINT_HOWS = ("zip", "town", "fix")


def location_text(source: str, place: dict) -> str:
    """leads.csv's location_from: what placed the lead. 'address' or 'search area' with a point; 'state named in
    address' (or country, or search area) for a place named with no point; 'town not found'; 'not on the map' (a
    point outside every outline); 'unknown' (no address and no single search area)."""
    if not source:
        return "unknown"
    how = place["how"]
    if how in POINT_HOWS:
        return source
    if how == "off map":
        return "not on the map"
    if how == "named":
        return f"{'state' if place['state'] else 'country'} named in {source}"
    return "town not found"


def type_column_of(run: Run) -> str:
    return next((c for c in run.plan.get("extra_columns", []) if re.search(r"type|categor|kind|segment", c, re.I)), "")


def build_leads(runs: list, merged: list, geo: Geo) -> list:
    """leads.csv's rows: each row's search area, agent and minute come from the run that found it first."""
    by_id = {r.run_id: r for r in runs}
    when = {}
    for run in runs:
        for r in run.raw:
            when.setdefault((run.run_id, r["agent"], r["checked_at"]), True)
    type_columns = list(dict.fromkeys(c for c in map(type_column_of, runs) if c))

    def first_finder(run, row):
        found = [a.strip() for a in (row.get("found_by") or row.get("agent") or "").split(",") if a.strip()]
        return next((a for a in found if (run.run_id, a, row.get("checked_at")) in when), found[0] if found else "")

    # the states the run's addresses name most: where a town with no state is looked for first
    counts = {}
    for row in merged:
        st = leadbook.place_of(row.get("address", ""))[1]
        if st in US_CODES:
            counts[st] = counts.get(st, 0) + 1
    home = sorted(counts, key=lambda s: -counts[s])
    fixes = {}
    for run in reversed(runs):  # the home's own fixes win
        fixes.update(read_fixes(run.folder))
    locator = Locator(geo, fixes, home)

    out = []
    for i, row in enumerate(merged, 1):
        run = by_id.get(row.get("run_id")) or runs[0]
        plan, agents = run.plan, run.state["agents"]
        finder = first_finder(run, row)
        rec = agents.get(finder) or {}
        model, effort = profile_of(plan, rec) if rec else ("", "")
        area, angle = agent_area(plan, rec) if rec else ("", "")
        found = parse_time(row.get("checked_at"))
        address = row.get("address", "")
        source = ""
        place = {"city": "", "state": "", "county": "", "country": "", "zip": "", "lat": "", "lon": "", "how": ""}
        if address.strip() and re.search(r"[A-Za-z]", address):
            place = locator.locate(address)
            source = "address"
        if place["how"] not in POINT_HOWS and rec and rec.get("kind") == "slice":
            places = leadbook.slice_of(plan, rec.get("slice", "")).get("places", [])
            if len(places) == 1:  # a slice of one place: the lead is somewhere in it
                fallback = locator.locate_area(places[0])
                # the address names no town, and the search area lies in the state or country it names (or it
                # names nothing): the search area says more. An address naming a town or another area wins.
                inside = not place["city"] and (fallback["state"] == place["state"] if place["state"]
                                                else fallback["country"] == place["country"])
                if fallback["how"] and (not place["how"] or (inside and fallback["how"] in POINT_HOWS)):
                    place, source = fallback, "search area"
                elif not source:
                    place, source = {**place, "city": tidy_town(places[0])}, "search area"
        location_from = location_text(source, place)
        contact = row.get("contact_name", "")
        if contact and row.get("contact_title"):
            contact = f"{contact} ({row['contact_title']})"
        out.append({
            "id": f"B{i:04d}", "run_id": row.get("run_id") or run.run_id, "config": row.get("config_id") or run.config_id,
            "found_at": iso_z(found), "name": row.get("name", ""), "website": row.get("website", ""),
            "decision": row.get("decision", ""), "level": row.get("confidence", ""), "method": row.get("method", ""),
            "found_by": finder, "model_effort": f"{model} · {effort}" if model else "",
            "agent_kind": agent_kind(rec) if rec else "", "search_area": area, "search_store_type": angle,
            "minute": num(round(run.seconds(found) / 60, 1)) if found else "", "times_found": row.get("times_found", ""),
            "has_email": "yes" if row.get("email") else "no", "has_phone": "yes" if row.get("phone") else "no",
            "has_contact": "yes" if row.get("contact_name") else "no", "locations": row.get("locations", ""),
            "city": place["city"], "county": place["county"], "state": place["state"], "country": place["country"],
            "zip": place["zip"], "location_from": location_from, "lat": num(place["lat"]), "lon": num(place["lon"]),
            "store_type": next((row[c] for c in [type_column_of(run)] + type_columns if c and row.get(c)), ""),
            "email": row.get("email", ""),
            "phone": row.get("phone", ""), "contact": contact, "reason": row.get("reason", ""),
            "contact_page": row.get("contact_page", ""), "contact_form": row.get("contact_form", ""),
            "request_form": row.get("request_form", ""), "locations_total": row.get("locations_total", ""),
            "other_contacts": row.get("other_contacts", ""), "business_key": row.get("business_key", ""),
            "location_key": row.get("location_key", ""), "found_via": row.get("found_via", ""),
            "location_of": row.get("location_of", ""), "config_id": row.get("config_id") or run.config_id,
            "decisions": row.get("decisions", ""), "seen_in_runs": row.get("seen_in_runs") or run.run_id,
            "last_found_at": iso_z(parse_time(row.get("last_found_at"))) or iso_z(found),
            "sources": row.get("sources", ""),
        })
    return out


def bucket(run: Run, moment) -> int:
    return int(max(0.0, run.seconds(moment)) // STEP)


def build_activity(run: Run, end_s: float) -> list:
    n = int(end_s // STEP) + 1
    rows = [{"run_id": run.run_id, "t_s": k * STEP, "minute": num(round(k * STEP / 60, 1)), "searches": 0, "reads_ok": 0,
             "reads_refused": 0, "rate_limited": 0, "yes": 0, "no": 0, "browser_reads": 0} for k in range(n)]
    for a in run.actions:
        t = parse_time(a.get("time"))
        if not t:
            continue
        r = rows[min(bucket(run, t), n - 1)]
        kind, outcome, tool = a.get("kind"), a.get("outcome"), a.get("tool")
        if kind == "search":
            r["searches"] += 1
        elif kind == "fetch":
            if outcome == "limited":
                r["rate_limited"] += 1
            elif tool == BROWSER_TOOL:
                r["browser_reads"] += 1
            elif outcome == "ok":
                r["reads_ok"] += 1
            elif outcome in leadbook.REFUSED:
                r["reads_refused"] += 1
        elif kind == "decision" and outcome in ("yes", "no"):
            r[outcome] += 1
        if kind == "search" and outcome == "limited":
            r["rate_limited"] += 1
    return rows


def build_queue(run: Run, retries: list, end_s: float) -> list:
    n = int(end_s // STEP) + 1
    counts = [0] * n
    for item in retries:
        t = parse_time(item.get("queued_at"))
        if t:
            counts[min(bucket(run, t), n - 1)] += 1
    return [{"run_id": run.run_id, "t_s": k * STEP, "minute": num(round(k * STEP / 60, 1)), "queued": counts[k]}
            for k in range(n)]


def build_pages(run: Run, retries: list) -> list:
    counts = {}
    for item in retries:
        status = item.get("status", "")
        if status == "done":
            key = (OUTCOME_LABELS.get(item.get("result", ""), item.get("result", "")), "done")
        elif status == "claimed":
            key = ("being read", "open")
        else:
            key = ("waiting", "open")
        counts[key] = counts.get(key, 0) + 1
    rows = [{"run_id": run.run_id, "outcome": k[0], "pages": v, "state": k[1]} for k, v in counts.items()]
    return sorted(rows, key=lambda r: (-r["pages"], r["outcome"]))


def build_slots(run: Run, previous: list, end_s: float) -> list:
    """The slot limits over the run: the plan's at the start, then each change a build has seen (leadbook keeps no
    log of them, so the earlier builds' rows carry the history)."""
    r = run.plan.get("run", {})
    rows = [{"run_id": run.run_id, "t_s": 0, "slots": num(r.get("slots")), "browser_slots": num(r.get("browser_slots"))}]
    for p in previous:
        try:
            t = int(float(p.get("t_s", "")))
        except ValueError:
            continue
        if t > 0 and (p.get("slots"), p.get("browser_slots")) != (rows[-1]["slots"], rows[-1]["browser_slots"]):
            rows.append({"run_id": run.run_id, "t_s": t, "slots": p.get("slots", ""),
                         "browser_slots": p.get("browser_slots", "")})
    now_slots = (num(run.state.get("slots", r.get("slots"))), num(run.state.get("browser_slots", r.get("browser_slots"))))
    if now_slots != (rows[-1]["slots"], rows[-1]["browser_slots"]):
        changed = parse_time((run.state.get("auto") or {}).get("changed_at"))
        t = round(run.seconds(changed)) if changed and run.seconds(changed) > int(rows[-1]["t_s"]) else round(end_s)
        rows.append({"run_id": run.run_id, "t_s": max(t, int(rows[-1]["t_s"]) + 1), "slots": now_slots[0],
                     "browser_slots": now_slots[1]})
    return rows


def build_run(run: Run, leads: list, retries: list, snapshot, ended: bool, all_final: bool = None,
              missing: tuple = ()) -> dict:
    """run.csv's row for one run of the list. It reads final only when every run in the list is over and finalized
    (all_final); a run finalized before the others reads ended."""
    plan, state = run.plan, run.state
    all_final = run.finalized if all_final is None else all_final
    leads = [row for row in leads if run.run_id in row["seen_in_runs"].split("; ")]
    r = plan.get("run", {})
    budget, retry_budget = r.get("budget", {}), r.get("retry_budget", {})
    backstop = r.get("backstop", {})
    limited = [parse_time(a.get("time")) for a in run.actions if a.get("outcome") == "limited"]
    limited = [t for t in limited if t]
    states = {}
    for row in leads:
        if row["state"]:
            states[row["state"]] = states.get(row["state"], 0) + 1
    countries = {}
    for row in leads:
        if row["country"]:
            countries[row["country"]] = countries.get(row["country"], 0) + 1
    area = max(states, key=lambda s: states[s]) if states else (max(countries, key=lambda c: countries[c])
                                                                 if countries else "")
    config_hash = run.config_id.split("#", 1)[1].strip() if "#" in run.config_id else ""
    status = "final" if all_final else ("ended" if ended else "live")
    note_text = (FINAL_NOTE if all_final else WAITING_NOTE if run.finalized else ENDED_NOTE if ended else LIVE_NOTE)
    if missing:
        note_text += f" Left out of the joined list: {', '.join(missing)}, whose folders are gone."
    return {
        "run_id": run.run_id, "config": plan.get("name", ""), "config_hash": config_hash, "search": plan.get("name", ""),
        "started": iso_offset(run.started), "finished": iso_offset(snapshot) if ended else "",
        "snapshot": iso_offset(snapshot), "minutes": num(round(run.seconds(snapshot) / 60, 1)),
        "slots": num(state.get("slots", r.get("slots"))), "browser_slots_at_start": num(r.get("browser_slots")),
        "browser_slots_now": num(state.get("browser_slots", r.get("browser_slots"))),
        "slices_planned": len(plan.get("slices", [])),
        "slices_waiting": len(state.get("queue", [])) + len(state.get("held", [])),
        "businesses_checked": len({row["business_key"] for row in leads}),
        "budget_searches": num(budget_number(budget.get("searches"))),
        "budget_reads": num(budget_number(budget.get("fetches"))),
        "budget_yes": num(budget_number(budget.get("max_leads"))),
        "browser_budget_reads": num(budget_number(retry_budget.get("fetches"))),
        "check_in_minutes": num(budget_number(backstop.get("check_in_minutes"))),
        "check_in_tokens": num(budget_number(backstop.get("tokens"))),
        "rate_limit_at_s": num(round(run.seconds(min(limited)))) if limited else "",
        "pages_for_browser": len(retries),
        "browser_read_ok": sum(1 for i in retries if i.get("status") == "done" and i.get("result") == "ok"),
        "browser_refused_again": sum(1 for i in retries if i.get("status") == "done"
                                     and i.get("result") in leadbook.RETRY_OUTCOMES),
        "browser_reading_now": sum(1 for i in retries if i.get("status") == "claimed"),
        "browser_waiting": sum(1 for i in retries if i.get("status") == "waiting"),
        "state": status, "state_note": note_text, "area_searched": area, "role": run.role, "joined_at": run.joined_at,
    }


TOKEN_KINDS = ("input", "cache_write", "cache_read", "output")


def build_prices(agents: list, prices: list) -> list:
    """The price rows of the models agents ran, for the page to cost each agent's token kinds. A model with no
    price row, or whose agents recorded no token kinds, gets no row: the page then leaves its cost blank rather
    than showing $0. A model with no price row is named on stderr."""
    known = {p.get("model") for p in prices}
    for model in sorted({a["model"] for a in agents if a["model"]} - known):
        note(f"no price for model {model} in assets/{PRICES.name}; its agents' cost is left blank.")
    counted = {a["model"] for a in agents if any(a.get(f"{k}_tokens") != "" for k in TOKEN_KINDS)}
    return [{k: p.get(k, "") for k in PRICE_COLUMNS} for p in prices if p.get("model") in counted]


# ---------------------------------------------------------------- writing

def csv_bytes(columns: list, rows: list) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: "" if row.get(c) is None else row.get(c) for c in columns})
    return buffer.getvalue().encode("utf-8")


def input_signature(home: Path) -> dict:
    """Size and time of every input of every run in the home's list (the home's own by bare name), and of its
    joined.json, so a join or an undo shows as a change."""
    out, folders = {}, [home]
    if leadbook.joined_of(home).get("members"):
        stat = (home / leadbook.JOINED).stat()
        out[leadbook.JOINED] = [stat.st_size, stat.st_mtime_ns]
        folders = [e["folder"] for e in leadbook.members_of(home) if e["folder"]]
    for folder in folders:
        for name in INPUTS:
            p = folder / name
            if p.is_file():
                s = p.stat()
                out[name if folder == home else f"{folder.name}/{name}"] = [s.st_size, s.st_mtime_ns]
    return out


def build(run_dir: Path, out: Path, geo: Geo = None) -> tuple:
    """Build the nine files in memory over every run in the list RUN is in, write them when they differ from the last
    build, and return (changed, ended, files): ended once every run in the list has ended."""
    home = home_of(run_dir)
    runs, missing = member_runs(home)
    signature = input_signature(home)
    geo = geo or Geo()
    prices = price_table()
    parts, ended, snapshots = [], {}, {}
    for run in runs:
        ended[run.run_id], snapshots[run.run_id] = run.ended(), run.last_time()
        try:
            rows = run.merged()
        except KeyError as gone:
            fail(damaged(run.folder, f"plan.json has no {gone.args[0]}" if gone.args else "a key is missing"))
        parts.append({"run_id": run.run_id, "search": run.search, "created": run.plan.get("created") or "",
                      "rows": rows, "extra": run.plan.get("extra_columns", []), "same_as": run.same_as()})
    settled = leadbook.list_settled(home, [run.folder for run in runs])
    leads = build_leads(runs, leadbook.combine_rows(parts, settled), geo)
    all_final = all(r.finalized for r in runs)
    previous = read_csv_text(out / "slot_history.csv")
    agents, run_rows, slots, activity, pages, queue = [], [], [], [], [], []
    for run in oldest_first(runs):
        end_s = max(0.0, run.seconds(snapshots[run.run_id]))
        retries = run.retries()
        agents += build_agents(run, prices, end_s)
        run_rows.append(build_run(run, leads, retries, snapshots[run.run_id], ended[run.run_id], all_final, missing))
        slots += build_slots(run, [p for p in previous if p.get("run_id") == run.run_id
                                   or (not p.get("run_id") and run.role == "home")], end_s)
        activity += build_activity(run, end_s)
        pages += build_pages(run, retries)
        queue += build_queue(run, retries, end_s)
    files = {
        "leads.csv": csv_bytes(LEADS_COLUMNS, leads),
        "places.json": json.dumps({"rows": place_rows(geo, leads)}, separators=(",", ":"),
                                  ensure_ascii=False).encode("utf-8"),
        "agents.csv": csv_bytes(AGENT_COLUMNS, agents),
        "run.csv": csv_bytes(RUN_COLUMNS, run_rows),
        "slot_history.csv": csv_bytes(SLOT_COLUMNS, slots),
        "activity.csv": csv_bytes(ACTIVITY_COLUMNS, activity),
        "prices.csv": csv_bytes(PRICE_COLUMNS, build_prices(agents, prices)),
        "browser_pages.csv": csv_bytes(PAGES_COLUMNS, pages),
        "browser_queue.csv": csv_bytes(QUEUE_COLUMNS, queue),
    }
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    whole = hashlib.sha256("".join(f"{n}:{hashes[n]}\n" for n in FILES).encode()).hexdigest()
    before = read_json_file(out / "fingerprint.json", {}) if (out / "fingerprint.json").is_file() else {}
    changed = before.get("all") != whole or any(not (out / n).is_file() for n in FILES)
    out.mkdir(parents=True, exist_ok=True)
    if changed:
        for name, data in files.items():
            tmp = out / f".{name}.tmp"
            tmp.write_bytes(data)
            os.replace(tmp, out / name)
    finger = {"all": whole, "files": hashes, "inputs": signature, "run": str(home)}
    tmp = out / ".fingerprint.json.tmp"
    tmp.write_text(json.dumps(finger, indent=1), encoding="utf-8")
    os.replace(tmp, out / "fingerprint.json")
    return changed, all(ended.values()) or all(r.ended() for r in runs), files


def wait_for_change(run_dir: Path, out: Path, seconds: float) -> None:
    """Return once the inputs of any run in the list differ from the last build's, or after `seconds`. run_dir is the
    home."""
    last = (read_json_file(out / "fingerprint.json", {}) or {}).get("inputs") if (out / "fingerprint.json").is_file() \
        else None
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if last is None:
            return
        now_sig = {k: list(v) for k, v in input_signature(run_dir).items()}
        if now_sig != last:
            return
        time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the dashboard's data files from a lead-finder run folder.")
    parser.add_argument("run", help="the run folder")
    parser.add_argument("--out", help="where to write the files (default RUN/dashboard)")
    parser.add_argument("--wait", type=float, metavar="SECONDS",
                        help="first wait until the run's inputs change, or this many seconds")
    args = parser.parse_args(argv)
    run_dir = Path(os.path.expanduser(args.run)).resolve()
    if not run_dir.is_dir():
        fail(f"no folder {run_dir}. Pass the run folder `leadbook.py init` printed.")
    home = home_of(run_dir)
    out = Path(os.path.expanduser(args.out)).resolve() if args.out else home / "dashboard"
    if args.wait is not None:
        if args.wait < 0:
            fail("--wait takes a number of seconds, 0 or more.")
        if not all(r.ended() for r in member_runs(home)[0]):  # a list that is over will not change: build now
            wait_for_change(home, out, args.wait)
    changed, ended, _ = build(run_dir, out)
    for name, link in leadbook.old_dashboards(home, out):
        note(leadbook.old_dashboard_line(home, name, link))
    print(f"{'CHANGED' if changed else 'UNCHANGED'} {out}")
    if args.wait is not None and ended:
        print(f"RUN OVER {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
