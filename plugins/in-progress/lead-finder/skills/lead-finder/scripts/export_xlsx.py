#!/usr/bin/env python3
"""Turn a finalized lead-finder run into one formatted Excel workbook.

    python3 export_xlsx.py RUN [--out FILE.xlsx]
    python3 export_xlsx.py HOME --combined [--out FILE.xlsx]

Run `leadbook.py finalize RUN` first. With --combined, the workbook of a joined list: HOME/combined/leads.xlsx from
HOME/combined/leads-final.csv (`leadbook.py combine` and every finalize of a run in the list build both; HOME may be
any run in the list), with the sheets Leads, All checked, Members and Summary. Sheets of a run's own workbook:
  Leads         the yes leads, best first, with blank Status and Notes columns to work from
  Changes       a check rerun only: each earlier business's decision before and after, and its new details
  All checked   every business the agents decided on, yes and no
  Conflicts     fields the agents disagreed on, and what was chosen
  Summary       the run's config ID and run ID, and its totals: searches, fetches, refusals, decisions,
                contacts, time, tokens
  Agents        each agent's slice, budget used and results
  Retries       pages the web tools could not read, and what the browser made of them
  Log           every search, fetch and decision, in order, with the tool that ran it

Status and Notes carry over from one rebuild to the next, matched by each business's key (then its website, then
its name), so a rebuild never wipes what the user wrote. They come from three places, the newest change winning:
  notes.csv            the run's own record of every status and note, kept beside the workbook
  dashboard-notes.csv  what the user saved on the run's dashboard (key, status, notes, updated_at), written there by
                       whoever refreshes the dashboard
  the workbook         a Status or Notes cell typed in Excel since the last rebuild (the file's save time)
A contact cell typed in Excel (a corrected phone, say) is not taken as data: it is listed in workbook-edits.csv for
the user's OK, applied with `leadbook.py resolve`, and the workbook as it was is kept in exports/. `--clear-edits`
empties that list once the user has answered. A joined list keeps these files in HOME/combined/, and also takes the
status and notes each of its runs keeps in its own notes.csv, the newest change winning as above.

Needs openpyxl (python3 -m pip install openpyxl). Values only, no formulas, so the file
needs no recalculation: text that starts with "=" is written as text, and reads back as it was.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.cell import Cell
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
except ImportError:
    sys.exit("error: export_xlsx.py needs openpyxl: run `python3 -m pip install openpyxl`, then try again")

HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(bold=True, color="FFFFFF")
LINK_FONT = Font(color="1D4ED8", underline="single")
WIDTHS = {"name": 32, "website": 30, "email": 30, "phone": 16, "address": 36, "locations": 10,
          "decision": 10, "confidence": 12, "times_found": 12, "votes": 14, "conflicts": 16,
          "reason": 60, "sources": 50, "found_by": 14, "checked_at": 22, "status": 14, "notes": 40,
          "values": 60, "field": 12, "chosen": 30, "key": 30, "note": 60, "metric": 28, "group": 18,
          "method": 12, "tools": 30, "found_before": 13, "url": 50, "lead": 28, "tool": 16,
          "contact_name": 24, "contact_title": 24, "staff": 12, "staff_evidence": 40, "change": 14,
          "before_decision": 15, "before_level": 12, "after_decision": 14, "after_level": 11, "new_details": 50,
          "from_run": 28, "locations_total": 10, "contact_page": 34, "contact_form": 34, "request_form": 34,
          "other_contacts": 40, "business_key": 30, "location_key": 36, "found_via": 11, "location_of": 36,
          "run_id": 28, "config_id": 28, "decisions": 34, "seen_in_runs": 34, "last_found_at": 22, "role": 10,
          "joined_at": 22, "finalized": 10, "rows": 8, "run": 28, "config": 24}
LINKS = ("website", "email", "contact_page", "contact_form", "request_form")  # columns whose cells open the page
CONFIDENCE_RANGE = [1, 5]  # the confidence key's levels: the colors run from amber at 1 to green at 5
NOTE_COLUMNS = ("status", "notes")  # the user's own columns: carried over, never overwritten by the run's data
TYPED_COLUMNS = ("name", "website", "email", "phone", "address", "contact_name", "contact_title", "contact_page",
                 "contact_form", "request_form", "other_contacts")  # contact cells whose hand edits are listed for an OK
NOTES_FIELDS = ["key", "name", "status", "notes", "updated_at", "from"]
EDIT_FIELDS = ["key", "name", "field", "typed", "run_value", "found_at", "workbook_kept"]
TEXT_CELLS = "_text_cells"  # in a snapshot: its workbook holds every "=..." as text (before 0.1.7, as a formula)
# what a workbook, being XML, cannot hold: control characters other than tab and line ends, and a few noncharacters
NOT_IN_EXCEL = re.compile(r"[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
KEEP_EXPORTS = 5  # the snapshots of the last few rebuilds, so a workbook saved from an older one still reads right
NUMERIC = {"confidence", "before_level", "after_level", "times_found", "locations", "locations_total", "searches",
           "fetches", "yes", "no", "tokens", "duration_ms", "seconds", "value", "minute", "rows"}


def read_rows(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def as_number(text: str):
    try:
        number = float(text)
    except (TypeError, ValueError):
        return text
    if not math.isfinite(number):  # "nan" and "inf" are words here: Excel has no such number
        return text
    return int(number) if number.is_integer() else number


def excel_text(value: str) -> str:
    """Text without the characters a workbook cannot hold: one of them, in one page's text, would stop the export."""
    return NOT_IN_EXCEL.sub("", value)


def text_cell(sheet, value: str):
    """A cell holding text as it is, less what a workbook cannot hold. openpyxl takes text that starts with "=" for a
    formula, and text such as #N/A for an error, but these values come from web pages and must never run in the
    user's workbook. The Text format keeps Excel from making one a formula when its cell is edited."""
    value = excel_text(value)
    cell = Cell(sheet, value=value)
    cell.data_type = "s"
    if value.startswith(("=", "+", "-", "@")):
        cell.number_format = "@"
    return cell


def safe_link(value: str, kind: str):
    value = (value or "").strip()
    if not value:
        return None
    if kind == "email" and "@" in value and " " not in value:
        return f"mailto:{value}"
    if kind != "email":
        if value.startswith(("http://", "https://")):
            return value
        if "." in value and " " not in value:
            return f"https://{value}"
    return None


def add_sheet(book, title: str, rows: list, columns: list, table: bool = True, links: bool = True):
    sheet = book.create_sheet(title)
    sheet.append([text_cell(sheet, c) for c in columns])
    for row in rows:
        values = [as_number(row.get(c, "")) if c in NUMERIC else row.get(c, "") for c in columns]
        sheet.append([text_cell(sheet, v) if isinstance(v, str) else v for v in values])
    for index, column in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(vertical="center")
        sheet.column_dimensions[get_column_letter(index)].width = WIDTHS.get(column, 18)
        if links and column in LINKS:
            for r in range(2, sheet.max_row + 1):
                target = safe_link(str(sheet.cell(row=r, column=index).value or ""), column)
                if target:
                    sheet.cell(row=r, column=index).hyperlink = target
                    sheet.cell(row=r, column=index).font = LINK_FONT
        if column in ("reason", "values", "note", "sources", "new_details"):
            for r in range(2, sheet.max_row + 1):
                sheet.cell(row=r, column=index).alignment = Alignment(wrap_text=True, vertical="top")
        if column in ("confidence", "before_level", "after_level") and sheet.max_row > 1:
            letter = get_column_letter(index)
            sheet.conditional_formatting.add(
                f"{letter}2:{letter}{sheet.max_row}",
                ColorScaleRule(start_type="num", start_value=CONFIDENCE_RANGE[0], start_color="FDE68A",
                               end_type="num", end_value=CONFIDENCE_RANGE[1], end_color="86EFAC"))
    sheet.freeze_panes = "B2"
    if table and rows:
        name = "".join(ch for ch in title.title() if ch.isalnum())
        ref = f"A1:{get_column_letter(len(columns))}{sheet.max_row}"
        grid = Table(displayName=name, ref=ref)
        grid.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        sheet.add_table(grid)
    elif rows:
        sheet.auto_filter.ref = sheet.dimensions
    return sheet


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def site_of(value: str) -> str:
    host = re.sub(r"^[a-z]+://", "", (value or "").strip().lower()).split("/")[0].split("?")[0]
    return host[4:] if host.startswith("www.") else host


def name_of(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (value or "").lower()))


def write_rows(path: Path, rows: list, fields: list) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


class Businesses:
    """Finds a business of this rebuild from a row of an earlier one: by its key (following keys the user joined with
    `resolve --same-as`), then by its website, then by its name, each only when it names one business."""

    def __init__(self, rows: list, per_location: bool, joined: dict):
        self.column = "location_key" if per_location else "business_key"
        self.joined, self.by_key, self.by_site, self.by_name, self.by_business = joined, {}, {}, {}, {}
        for row in rows:
            key = self.key_of(row)
            self.by_key[key] = row
            self.by_business.setdefault(row.get("business_key") or key, []).append(key)
            if site_of(row.get("website")):
                self.by_site.setdefault(site_of(row.get("website")), []).append(key)
            self.by_name.setdefault(name_of(row.get("name")), []).append(key)

    def key_of(self, row: dict) -> str:
        return row.get(self.column) or row.get("business_key") or site_of(row.get("website")) or name_of(row.get("name"))

    def find(self, key: str, row: dict = None) -> str:
        seen = set()
        while key and key not in self.by_key and key in self.joined and key not in seen:
            seen.add(key)
            key = self.joined[key]
        if key in self.by_key:
            return key
        row = row or {}
        for index, value in ((self.by_site, site_of(row.get("website"))), (self.by_name, name_of(row.get("name")))):
            if value and len(set(index.get(value, []))) == 1:
                return index[value][0]
        return ""

    def every(self, key: str, row: dict = None) -> list:
        """The rows a business key names: all its locations in a run of one row per location."""
        seen = set()
        while key and key not in self.by_business and key in self.joined and key not in seen:
            seen.add(key)
            key = self.joined[key]
        found = self.by_business.get(key) or [self.find(key, row)]
        return [k for k in found if k]


def read_workbook(path: Path) -> tuple:
    """(the rebuild stamp it was written with, its Leads and All checked rows as text), or ('', []) when unreadable.
    A formula cell reads as the result Excel kept, or as its own text when there is none; `_formulas` names those."""
    try:
        book, formulas = load_workbook(path, read_only=True, data_only=True), load_workbook(path, read_only=True)
    except Exception:
        return "", []
    stamp, rows = "", []
    if "Summary" in book.sheetnames:
        for values in book["Summary"].iter_rows(min_row=2, values_only=True):
            if values and len(values) > 2 and values[1] == "rebuilt_at":
                stamp = str(values[2] or "")
    for title in ("Leads", "All checked"):
        if title not in book.sheetnames:
            continue
        lines, typed = book[title].iter_rows(values_only=True), formulas[title].iter_rows(values_only=True)
        header = [str(h or "") for h in next(lines, [])]
        next(typed, None)
        for values, raw in zip(lines, typed):
            found = {h: f for h, v, f in zip(header, values, raw) if isinstance(f, str) and f != v}
            rows.append({h: found.get(h, "") if v is None else str(v) for h, v in zip(header, values)}
                        | {"_sheet": title, "_formulas": set(found)})
    book.close()
    formulas.close()
    return stamp, rows


def same_as_of(run: Path) -> dict:
    """The keys the user joined with `resolve --same-as` in a run."""
    resolutions = run / "resolutions.json"
    return (json.loads(resolutions.read_text(encoding="utf-8")).get("_same_as") or {}) if resolutions.exists() else {}


def carry_over(run: Path, out: Path, final: list, per_location: bool, stamp: str, joined: dict = None,
               also: tuple = ()) -> tuple:
    """The status and notes of each business for this rebuild, keyed as `Businesses` keys them, and what to report.
    run: the folder holding notes.csv and dashboard-notes.csv. also: more notes.csv files (a joined list's runs)."""
    found = Businesses(final, per_location, same_as_of(run) if joined is None else joined)
    notes = {}
    for row in read_rows(run / "notes.csv"):
        key = found.find(row.get("key", ""), row)
        if key:
            notes[key] = {**row, "key": key}
    changes = []  # (time, key, status, notes, from)
    for row in read_rows(run / "dashboard-notes.csv"):  # the dashboard saves one entry per business
        for key in found.every(row.get("key", ""), row):
            changes.append((row.get("updated_at") or "", key, row.get("status", ""), row.get("notes", ""), "dashboard"))
    for path in also:  # what each run of a joined list keeps: typed in its own workbook, or from the dashboard
        for row in read_rows(path):
            for key in found.every(row.get("key", ""), row):
                changes.append((row.get("updated_at") or "", key, row.get("status", ""), row.get("notes", ""),
                                "dashboard" if row.get("from") == "dashboard" else "run's own workbook"))
    typed, report = [], {"overridden": [], "edits": 0, "kept": ""}
    if out.exists():
        made, rows = read_workbook(out)
        snapshot_path = run / "exports" / f"{made}.json"
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8")) if made and snapshot_path.exists() else None
        saved = datetime.fromtimestamp(out.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        current = {found.key_of(r): r for r in final}
        seen = set()
        for row in rows:
            key = found.find(row.get("business_key") if not per_location else row.get("location_key"), row)
            if not key or key in seen:
                continue
            seen.add(key)
            before = (snapshot or {}).get(key, {})
            had = notes.get(key, {})
            if not (snapshot or {}).get(TEXT_CELLS):
                # that workbook holds "=..." as a formula: Excel shows its result, or a blank once it repaired the
                # file, and neither is something the user typed
                for column in NOTE_COLUMNS + TYPED_COLUMNS:
                    was = before.get(column) or had.get(column) or ""
                    if was.startswith("=") and (column in row["_formulas"] or not row.get(column)):
                        row[column] = was
            edited = [c for c in NOTE_COLUMNS if row.get(c, "") != (before.get(c, "") if snapshot is not None
                                                                     else had.get(c, ""))]
            if edited and (snapshot is not None or any(row.get(c) for c in NOTE_COLUMNS)):
                changes.append((saved, key, row.get("status", ""), row.get("notes", ""), "workbook"))
            if snapshot is None:
                continue
            for column in TYPED_COLUMNS:
                value = row.get(column, "")
                if column in before and value != before[column] and value != current[key].get(column, ""):
                    typed.append({"key": current[key].get("business_key") or key, "name": current[key].get("name", ""),
                                  "field": column, "typed": value, "run_value": current[key].get(column, ""),
                                  "found_at": saved})
    for key in {c[1] for c in changes}:  # a change counts when it is newer than the record and says something else
        had = notes.get(key, {})
        new = sorted(c for c in changes if c[1] == key and c[0] > had.get("updated_at", "")
                     and (c[2], c[3]) != (had.get("status", ""), had.get("notes", "")))
        if not new:
            continue
        when, _, status, note, source = new[-1]
        name = found.by_key[key].get("name", "")
        for older in new[:-1]:  # changed in both places since the last rebuild: the newer is kept, the older listed
            if (older[2], older[3]) != (status, note):
                report["overridden"].append(f"{name or key}: the {older[4]}'s older entry ({older[2]} / {older[3]})")
        notes[key] = {"key": key, "name": name, "status": status, "notes": note, "updated_at": when, "from": source}
    edits_path = run / "workbook-edits.csv"
    waiting = [e for e in read_rows(edits_path)
               if next((r.get(e["field"], "") for r in final if r.get("business_key") == e["key"]), None) != e["typed"]]
    for edit in typed:
        if not any((w["key"], w["field"], w["typed"]) == (edit["key"], edit["field"], edit["typed"]) for w in waiting):
            waiting.append(edit)
    if (typed or report["overridden"]) and out.exists():
        (run / "exports").mkdir(exist_ok=True)
        kept = run / "exports" / f"leads-before-{stamp}.xlsx"
        shutil.copy2(out, kept)
        report["kept"] = str(kept.relative_to(run))
        for edit in typed:
            edit["workbook_kept"] = report["kept"]
    if waiting or edits_path.exists():
        write_rows(edits_path, waiting, EDIT_FIELDS)
    report["edits"] = len(waiting)
    rows = sorted(notes.values(), key=lambda r: r.get("name", "").lower())
    if rows or (run / "notes.csv").exists():
        write_rows(run / "notes.csv", rows, NOTES_FIELDS)
    return found, notes, report


def save_snapshot(run: Path, stamp: str, found: Businesses, final: list, notes: dict) -> None:
    """What this rebuild wrote for each business, so the next one can tell a cell typed in Excel from the run's data."""
    folder = run / "exports"
    folder.mkdir(exist_ok=True)
    snapshot = {TEXT_CELLS: True}
    for row in final:
        key = found.key_of(row)
        snapshot[key] = {c: excel_text(str(row.get(c, "") or "")) for c in TYPED_COLUMNS if c in row}
        snapshot[key].update({c: excel_text(notes.get(key, {}).get(c, "")) for c in NOTE_COLUMNS})
    (folder / f"{stamp}.json").write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    for old in sorted(folder.glob("*.json"))[:-KEEP_EXPORTS]:
        old.unlink()


def home_folder(run: Path) -> Path:
    """The home of a joined list a run is in: the run itself, or the run its joined.json names (beside it, else at
    the path it kept)."""
    record = json.loads((run / "joined.json").read_text(encoding="utf-8")) if (run / "joined.json").is_file() else {}
    if not record.get("home") or "members" in record:
        return run
    for found in (run.parent / record["home"], Path(record.get("path") or record["home"])):
        if (found / "plan.json").is_file():
            return found.resolve()
    sys.exit(f"error: {run.name} joined {record['home']}, which is gone")


def member_folders(home: Path) -> list:
    record = json.loads((home / "joined.json").read_text(encoding="utf-8")) if (home / "joined.json").is_file() else {}
    out = []
    for m in record.get("members") or []:
        for found in (home.parent / m.get("run", ""), Path(m.get("path") or "")):
            if m.get("run") and (found / "plan.json").is_file():
                out.append(found.resolve())
                break
    return out or [home]


def save_book(book, out: Path, stamp: str) -> Path:
    try:
        book.save(out)
    except PermissionError:  # open in Excel on Windows: write beside it rather than lose the rebuild
        out = out.with_name(f"{out.stem}-{stamp}{out.suffix}")
        book.save(out)
        print(f"The workbook was open, so this rebuild went to {out.name}: close the other, then rebuild again.")
    return out


def report_lines(report: dict) -> None:
    for line in report["overridden"]:
        print(f"Status or notes changed in both places for {line} is in {report['kept'] or 'the previous workbook'}; "
              "the newer was kept.")
    if report["edits"]:
        print(f"{report['edits']} contact cells typed in the workbook differ from the run's data: they are listed in "
              f"workbook-edits.csv{' and the workbook as it was is in ' + report['kept'] if report['kept'] else ''}. "
              "Ask the user which to keep; apply each with `leadbook.py resolve RUN --key KEY --field FIELD --value "
              "VALUE`, then rebuild with `--clear-edits`.")


def combined(run: Path, args) -> None:
    """The workbook of a joined list, from HOME/combined/leads-final.csv: one row per location over every run."""
    home = home_folder(run)
    data = home / "combined"
    if not (data / "leads-final.csv").is_file():
        sys.exit(f"error: no combined/leads-final.csv in {home}; run `leadbook.py combine` first")
    if args.clear_edits and (data / "workbook-edits.csv").exists():
        write_rows(data / "workbook-edits.csv", [], EDIT_FIELDS)
    final = read_rows(data / "leads-final.csv")
    members = member_folders(home)
    joined = {}
    for folder in members:
        joined.update(same_as_of(folder))
    columns = list(final[0]) if final else ["name"]
    lead_columns = [c for c in columns if c not in {"decision", "votes"}] + list(NOTE_COLUMNS)
    out = Path(args.out).expanduser().resolve() if args.out else data / "leads.xlsx"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    found, notes, report = carry_over(data, out, final, True, stamp, joined,
                                      tuple(f / "notes.csv" for f in members))
    final = [{**r, **{c: notes.get(found.key_of(r), {}).get(c, "") for c in NOTE_COLUMNS}} for r in final]
    book = Workbook()
    book.remove(book.active)
    add_sheet(book, "Leads", [r for r in final if r.get("decision") == "yes"], lead_columns)
    add_sheet(book, "All checked", final, columns + list(NOTE_COLUMNS))
    listed = read_rows(data / "members.csv")
    add_sheet(book, "Members", listed, list(listed[0]) if listed else ["run"], links=False)
    summary = add_sheet(book, "Summary", [
        {"group": "joined list", "metric": "home", "value": home.name, "unit": "the run the others joined"},
        {"group": "joined list", "metric": "runs", "value": str(len(listed)), "unit": "runs in the list"},
        {"group": "joined list", "metric": "locations", "value": str(len(final)), "unit": "rows, one per location"},
        {"group": "workbook", "metric": "rebuilt_at", "value": stamp, "unit": "the rebuild this file came from"}],
        ["group", "metric", "value", "unit"], table=False, links=False)
    summary.sheet_properties.tabColor = "1F2937"
    out = save_book(book, out, stamp)
    save_snapshot(data, stamp, found, final, notes)
    yes = sum(1 for r in final if r.get("decision") == "yes")
    worked = sum(1 for n in notes.values() if n.get("status") or n.get("notes"))
    print(f"wrote {out}: {yes} yes leads, {len(final)} locations checked over {len(listed)} runs"
          + (f", status or notes on {worked} locations" if worked else ""))
    report_lines(report)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Export a finalized lead-finder run to Excel.")
    parser.add_argument("run")
    parser.add_argument("--out")
    parser.add_argument("--clear-edits", action="store_true",
                        help="empty workbook-edits.csv once the user has answered each edit it lists, then rebuild")
    parser.add_argument("--combined", action="store_true",
                        help="the joined list's workbook: HOME/combined/leads.xlsx (RUN may be any run in the list)")
    args = parser.parse_args(argv)
    run = Path(args.run).expanduser().resolve()
    if args.combined:
        combined(run, args)
        return
    if args.clear_edits and (run / "workbook-edits.csv").exists():
        write_rows(run / "workbook-edits.csv", [], EDIT_FIELDS)
    final = read_rows(run / "leads-final.csv")
    if not (run / "leads-final.csv").exists():
        sys.exit(f"error: no leads-final.csv in {run}; run `leadbook.py finalize` first")
    plan_path = run / "plan.json"
    if not plan_path.exists() or json.loads(plan_path.read_text(encoding="utf-8")).get("confidence_scale") != "1-5":
        sys.exit(f"error: {run} was made by an earlier lead-finder, before the 1 to 5 confidence key, and this "
                 "version can't read it. Start a new run of its search.")
    columns = list(final[0]) if final else ["name"]
    drop = {"decision", "votes"}
    lead_columns = [c for c in columns if c not in drop] + list(NOTE_COLUMNS)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    per_location = plan.get("keys", 1) >= 2 and plan.get("one_row_per") == "location"
    out = Path(args.out).expanduser().resolve() if args.out else run / "leads.xlsx"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    found, notes, report = carry_over(run, out, final, per_location, stamp)
    final = [{**r, **{c: notes.get(found.key_of(r), {}).get(c, "") for c in NOTE_COLUMNS}} for r in final]

    book = Workbook()
    book.remove(book.active)
    add_sheet(book, "Leads", [r for r in final if r.get("decision") == "yes"], lead_columns)
    changes = read_rows(run / "changes.csv")
    if (run / "changes.csv").exists():
        add_sheet(book, "Changes", changes, ["change", "name", "website", "before_decision", "before_level",
                                             "after_decision", "after_level", "new_details", "reason", "from_run"])
    add_sheet(book, "All checked", final, columns + list(NOTE_COLUMNS))
    conflicts = read_rows(run / "conflicts.csv")
    add_sheet(book, "Conflicts", conflicts, ["name", "field", "chosen", "values", "settled", "key"])
    metrics = read_rows(run / "metrics.csv") + [{"group": "workbook", "metric": "rebuilt_at", "value": stamp,
                                                  "unit": "the rebuild this file came from"}]
    summary = add_sheet(book, "Summary", metrics, ["group", "metric", "value", "unit"],
                        table=False, links=False)
    summary.sheet_properties.tabColor = "1F2937"
    agents = read_rows(run / "agents.csv")
    add_sheet(book, "Agents", agents, list(agents[0]) if agents else ["agent"], links=False)
    add_sheet(book, "Retries", read_rows(run / "retries.csv"),
              ["url", "outcome", "from_agent", "lead", "status", "by", "result", "queued_at"], links=False)
    log = read_rows(run / "actions.csv")
    add_sheet(book, "Log", log, ["time", "agent", "kind", "outcome", "seconds", "tool", "note"], table=False,
              links=False)

    out = save_book(book, out, stamp)
    save_snapshot(run, stamp, found, final, notes)
    yes = sum(1 for r in final if r.get("decision") == "yes")
    moved = sum(1 for c in changes if c.get("change") in ("no to yes", "yes to no"))
    worked = sum(1 for n in notes.values() if n.get("status") or n.get("notes"))
    print(f"wrote {out}: {yes} yes leads, {len(final)} businesses checked, {len(conflicts)} conflicts listed"
          + (f", {len(changes)} earlier businesses in Changes ({moved} changed decision)" if changes else "")
          + (f", status or notes on {worked} businesses" if worked else ""))
    report_lines(report)


if __name__ == "__main__":
    main()
