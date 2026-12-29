#!/usr/bin/env python3
"""The bookkeeping between a run folder and its dashboard, a Claude artifact made from the Data type.

The artifact tools run in the chat (or the dashboard keeper agent), not here: each command prints what to send them,
as JSON, and records what came back. Files live in RUN/dashboard/: the nine refresh.py writes, artifact.json (the
dashboard's slug and link) and uploaded.json (what each dataset points at now).

A run in a joined list (`leadbook.py join`) has one dashboard, its home's: every command given any run of the list acts
on HOME/dashboard/. A run's own dashboard from before it joined is left as it was; `sync` says once that it is no
longer updated.

    python3 dashboard.py setup RUN --slug SLUG --url URL   keep a new dashboard with the run; print its first writes
    python3 dashboard.py page RUN [--stored FILE]          the page files to write, or none when the stored copy matches
    python3 dashboard.py sync RUN [--stage DIR]            the files changed since the last upload, copied for sending
    python3 dashboard.py record RUN --urls JSON [--datasets FILE] [--over]
                                                           after the upload: the dataset writes; the uploads they replace
                                                           are kept on a list, not deleted
    python3 dashboard.py cleanup RUN                       the replaced uploads, to delete once the user says so
    python3 dashboard.py notes RUN --worked FILE [--datasets FILE]
                                                           the status and notes saved on the dashboard into the run
                                                           (and the workbook); prints notes typed in Excel to write back.
                                                           A joined list: into each run that holds the business, and
                                                           HOME/combined/ (the combined workbook too)

FILE is what db_list or db_get saved with as_file: one JSON object per line (id, data, version), after a notice.

Nothing is deleted while a run goes: Claude Code asks the user before every delete_asset call, and a prompt
every few minutes pulls the chat away from the run. The replaced uploads are unused; `cleanup` lists them for one
sitting with the user, or they stay.

upload_asset sends only files inside the session's own folders, and an app session cannot add ~/.claude/lead-finder
as one. So `sync` copies the files to send into lead-finder-upload/RUN under the folder it runs in (the session's
working folder, or --stage DIR), which git ignores, and `record` deletes those copies once the upload is recorded.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import leadbook  # noqa: E402  (the run folder's files and the joined list)

TEMPLATE = SCRIPTS.parent / "assets" / "dashboard"
SPEC = json.loads((TEMPLATE / "datasets.json").read_text(encoding="utf-8"))
NOTE_FIELDS = ["key", "status", "notes", "updated_at"]
STAGE = "lead-finder-upload"  # the copies sent with upload_asset, under the session's folder


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(message: str) -> None:
    sys.exit(f"error: {message}")


def folder(run: str) -> Path:
    """The run folder that keeps the dashboard: the run's own, or for a run in a joined list, its home's."""
    path = Path(run).expanduser().resolve()
    if not (path / "plan.json").is_file():
        fail(f"{path} is not a lead-finder run folder")
    path = leadbook.home_of(path)
    (path / "dashboard").mkdir(exist_ok=True)
    return path


def read_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stored(path: str) -> dict:
    """Documents from a db_list or db_get file saved with as_file, by id: {id: (data, version)}."""
    out = {}
    if not path:
        return out
    for line in Path(path).expanduser().read_text(encoding="utf-8").splitlines():
        start = line.find("{")
        if start < 0:
            continue
        try:
            doc = json.loads(line[start:])
        except ValueError:
            continue
        if isinstance(doc, dict) and "id" in doc:
            out[str(doc["id"])] = (doc.get("data") or {}, doc.get("version"))
    return out


def op(path: str, data: dict, version=None, kind: str = "set") -> dict:
    """One db_write op. A document that exists needs the version last read, and keeps what an update leaves out."""
    entry = {"op": kind if version is not None else "set", "path": path, "data": data}
    if version is not None:
        entry["ifVersion"] = version
    return entry


def artifact(run: Path) -> dict:
    found = read_json(run / "dashboard" / "artifact.json", {})
    if not found.get("slug"):
        fail(f"{run.name} has no dashboard yet: create one, then run `dashboard.py setup RUN --slug SLUG --url URL`")
    return found


def blob_id(url: str) -> str:
    return url.rsplit("/", 1)[-1] if url and url.startswith("/_blob/") else ""


def cmd_setup(args) -> None:
    run = folder(args.run)
    plan = read_json(run / "plan.json", {})
    write_json(run / "dashboard" / "artifact.json", {"slug": args.slug, "url": args.url, "created_at": now()})
    subprocess.run([sys.executable, str(SCRIPTS / "leadbook.py"), "link", str(run), "--dashboard", args.url],
                   check=True, capture_output=True)
    index = leadbook.configs_dir() / "dashboards.csv"  # every dashboard, by the config it shows
    if index.parent.is_dir():
        new = not index.is_file()
        with open(index, "a", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            if new:
                writer.writerow(["config", "run", "url", "slug", "created_at"])
            writer.writerow([plan.get("name", ""), run.name, args.url, args.slug, now()])
    store = {key: d for key, d in SPEC["datasets"].items() if "store" in d}
    ops = [op("dash/meta", {"title": f"{plan.get('name') or run.name}: leads"})]
    ops += [op(f"datasets/{key}", {"title": d["title"], "description": d["description"],
                                   "source": {"kind": "store", "path": d["store"]}}) for key, d in store.items()]
    print(f"Kept {args.url} with {run.name}. Send this db_write (slug {args.slug}), then launch the dashboard "
          "keeper, which writes the page and the data (without one: `dashboard.py page RUN`, then `sync`):")
    print(json.dumps({"ops": ops}, ensure_ascii=False))


def cmd_page(args) -> None:
    run = folder(args.run)
    slug = artifact(run)["slug"]
    docs = stored(args.stored)
    todo = []
    for name in SPEC["page"]:
        path = TEMPLATE / name
        text = path.read_text(encoding="utf-8")
        data, version = docs.get(name, ({}, None))
        if data.get("text") != text:
            todo.append({"doc": f"files/{name}", "path": str(path), "ifVersion": version,
                         "sha256": hashlib.sha256(text.encode()).hexdigest()})
    if not todo:
        print(f"PAGE OK: the stored page matches the template ({', '.join(SPEC['page'])})")
        return
    print(f"PAGE WRITE: {len(todo)} files differ from the template. For each, Read the file at path and send "
          f"db_write (slug {slug}) with one op: set at doc with data {{\"text\": <the whole file, exactly>}}, and "
          "ifVersion when it is not null. One file per call. Then list `files` with as_file and run "
          "`dashboard.py page RUN --stored FILE` again until it prints PAGE OK.")
    print(json.dumps(todo, ensure_ascii=False))


def files_of() -> dict:
    return {key: d for key, d in SPEC["datasets"].items() if "file" in d}


def sendable(run: Path, base: Path) -> bool:
    """The run folder is inside base, with no hidden folder on the way, so the session may send its files as they are."""
    try:
        parts = run.relative_to(base).parts
    except ValueError:
        return False
    return not any(part.startswith(".") for part in parts)


def staged(run: Path, source: Path, names: list[str], dest: Path | None = None) -> None:
    """Keep what `sync` hands over for sending: the copies' folder, if any, and each file's hash as sent. `record`
    takes the hash from here, since a refresh may rebuild the run's own file while the upload is on its way."""
    write_json(run / "dashboard" / "staged.json", {"folder": str(dest or ""), "files": names, "at": now(),
                                                   "sha256": {name: digest(source / name) for name in names}})


def stage(run: Path, names: list[str], where: str | None) -> Path | None:
    """Copy the files to send into lead-finder-upload/RUN under the session's folder; None when no copy is needed."""
    base = Path(where).expanduser().resolve() if where else Path.cwd().resolve()
    unstage(run)
    staged(run, run / "dashboard", names)
    if sendable(run, base):
        return None
    dest = base / STAGE / run.name
    dest.mkdir(parents=True, exist_ok=True)
    ignore = dest.parent / ".gitignore"
    if not ignore.is_file():
        ignore.write_text("# lead-finder's dashboard uploads: copies of a run's files, deleted once sent\n*\n",
                          encoding="utf-8")
    for name in names:
        shutil.copy2(run / "dashboard" / name, dest / name)
    staged(run, dest, names, dest)
    return dest


def unstage(run: Path) -> None:
    """Delete the copies `sync` made, and their folders once empty. Only the files it lists, in a folder it named."""
    record = run / "dashboard" / "staged.json"
    found = read_json(record, {})
    dest = Path(found.get("folder") or "")
    if dest.name == run.name and dest.parent.name == STAGE:
        for name in found.get("files", []):
            (dest / Path(name).name).unlink(missing_ok=True)
        for empty in (dest, dest.parent):
            leftover = [p for p in empty.iterdir() if p.name != ".gitignore"] if empty.is_dir() else [None]
            if leftover:
                break
            (empty / ".gitignore").unlink(missing_ok=True)
            empty.rmdir()
    record.unlink(missing_ok=True)


def cmd_sync(args) -> None:
    run = folder(args.run)
    artifact(run)
    for name, link in leadbook.old_dashboards(run, run / "dashboard"):
        print(leadbook.old_dashboard_line(run, name, link))
    uploaded = read_json(run / "dashboard" / "uploaded.json", {})
    changed, missing = [], []
    for key, d in files_of().items():
        path = run / "dashboard" / d["file"]
        if not path.is_file():
            missing.append(d["file"])
        elif uploaded.get(key, {}).get("sha256") != digest(path):
            changed.append({"name": d["file"], "path": str(path)})
    if missing:
        print(f"NOT BUILT: {', '.join(missing)}; run refresh.py RUN first")
    if not changed:
        print("NOTHING TO UPLOAD")
        return
    try:
        dest = stage(run, [c["name"] for c in changed], args.stage)
    except OSError as error:
        dest = None
        print(f"NOT COPIED: {error}. Sending the run folder's own files; if the upload is refused, run sync again "
              "with --stage set to this session's working folder")
    if dest:
        for c in changed:
            c["path"] = str(dest / c["name"])
    print(f"UPLOAD {len(changed)}: send these to upload_asset in one call"
          + (f" (copies in {dest}, a folder this session may send from)" if dest else "")
          + ", then run `dashboard.py record RUN --urls '{\"<name>\": \"<url>\", ...}'` with the url each one got, "
          "and --datasets FILE from db_list datasets.")
    print(json.dumps(changed, ensure_ascii=False))


def cmd_record(args) -> None:
    run = folder(args.run)
    artifact(run)
    try:
        urls = json.loads(args.urls)
    except ValueError:
        fail("--urls is JSON: {\"leads.csv\": \"/_blob/...\", ...}")
    uploaded = read_json(run / "dashboard" / "uploaded.json", {})
    docs = stored(args.datasets)
    sent = read_json(run / "dashboard" / "staged.json", {}).get("sha256", {})
    ops, old = [], uploaded.get("replaced", [])
    for key, d in files_of().items():
        url = urls.get(d["file"])
        if not url:
            continue
        if not url.startswith("/_blob/"):
            fail(f"{d['file']}: {url} is not an upload's url (/_blob/<id>)")
        _, version = docs.get(key, ({}, None))
        if version is None and uploaded.get(key):
            fail(f"datasets/{key} exists: list the collection datasets with as_file and pass that file as --datasets, "
                 "so each write carries the version the store asks for")
        data = {"title": d["title"], "description": d["description"], "fixed": bool(args.over),
                "source": {"kind": "file", "url": url, "name": d["file"], "format": d["format"]},
                "updated": {"at": now(), "by": d["by"]}}
        ops.append(op(f"datasets/{key}", data, version, "update"))
        before = uploaded.get(key, {}).get("url")
        if before and before != url and blob_id(before) and blob_id(before) not in [o["id"] for o in old]:
            old.append({"id": blob_id(before), "file": d["file"], "at": now()})
        # what `sync` handed over, never the file as it is now; unknown (no sync before it) means the next sync sends it
        uploaded[key] = {"sha256": sent.get(d["file"], ""), "url": url, "at": now()}
    if not ops:
        fail("none of --urls names a dataset file")
    if old:
        uploaded["replaced"] = old
    write_json(run / "dashboard" / "uploaded.json", uploaded)
    unstage(run)
    slug = artifact(run)["slug"]
    print(f"WRITE: send this db_write (slug {slug}). Delete nothing: the uploads it replaces are listed for "
          "`dashboard.py cleanup`" + (". The run is over: its files are now fixed." if args.over else "."))
    print(json.dumps({"ops": ops, "delete": []}, ensure_ascii=False))


def cmd_cleanup(args) -> None:
    run = folder(args.run)
    slug = artifact(run)["slug"]
    uploaded = read_json(run / "dashboard" / "uploaded.json", {})
    old = uploaded.pop("replaced", [])
    if not old:
        print("NOTHING TO DELETE")
        return
    write_json(run / "dashboard" / "uploaded.json", uploaded)
    print(f"DELETE {len(old)}: uploads the dashboard no longer uses. Only with the user's yes (each delete_asset call "
          f"asks them): call delete_asset (slug {slug}) once per id. They are off the list now; one left undeleted "
          "just stays unused.")
    print(json.dumps([o["id"] for o in old]))


def cmd_notes(args) -> None:
    run = folder(args.run)
    slug = artifact(run)["slug"]
    rows = [{"key": data.get("key", ""), "status": data.get("status", ""), "notes": data.get("notes", ""),
             "updated_at": data.get("updated_at", ""), "_id": doc_id, "_version": version}
            for doc_id, (data, version) in stored(args.worked).items() if data.get("key")]
    if leadbook.joined_of(run).get("members"):
        workbooks = joined_notes(run, rows)
    else:
        write_notes(run / "dashboard-notes.csv", rows)
        print(f"{len(rows)} businesses have a status or notes saved on the dashboard (dashboard-notes.csv)")
        rebuild(run)
        workbooks = [(run / "notes.csv", run / "leads-final.csv", None)]
    on_page = {r["key"]: r for r in rows}
    back = {}
    for notes, final, keys in workbooks:  # typed in a workbook since: newest first wins per business
        for row in read_rows(notes):
            if row.get("from") != "workbook":
                continue
            key = business_of(final, row["key"])
            key = (keys or {}).get(key, key)
            if key in back and back[key]["updated_at"] >= row.get("updated_at", ""):
                continue
            back[key] = row
    ops = []
    for key, row in back.items():
        page = on_page.get(key)
        if page and (page["status"], page["notes"]) == (row["status"], row["notes"]):
            continue
        if page and page["updated_at"] >= row.get("updated_at", ""):
            continue
        ops.append(op(f"data/worked/{doc_id_of(key)}", {"key": key, "status": row["status"], "notes": row["notes"],
                                                         "updated_at": row.get("updated_at") or now()},
                      page["_version"] if page else None))
    if ops:
        print(f"WRITE BACK {len(ops)}: status or notes typed in the workbook since. Send this db_write (slug {slug}):")
        print(json.dumps({"ops": ops}, ensure_ascii=False))


def joined_notes(home: Path, rows: list) -> list:
    """A joined list's notes: all of them into HOME/combined/, and each business's into every run that holds it,
    under that run's own key. Rebuilds the runs' workbooks and the combined one. Returns the notes.csv files to write
    back from: (notes.csv, the leads-final.csv its keys come from, {a run's own key: the list's key} or None)."""
    parts, _, _ = leadbook.member_parts(home)
    held = {}
    leadbook.combine_rows(parts, leadbook.home_settled(home, parts), held)
    combined = home / leadbook.COMBINED
    combined.mkdir(exist_ok=True)
    write_notes(combined / "dashboard-notes.csv", rows)
    reached, workbooks, folders = [], [], []
    for m in leadbook.members_of(home):
        if not m["folder"]:
            continue
        folder_, run_id = m["folder"], leadbook.run_id_of(m["folder"], leadbook.load_plan(m["folder"]))
        folders.append(folder_)
        mine = [{**r, "key": own} for r in rows for own in held.get(r["key"], {}).get(run_id, [])]
        keys = {own: key for key, runs in held.items() for own in runs.get(run_id, [])}
        workbooks.append((folder_ / "notes.csv", folder_ / "leads-final.csv", keys))
        if mine:
            write_notes(folder_ / "dashboard-notes.csv", mine, keep=True)
            reached.append(f"{folder_.name} ({len(mine)})")
    print(f"{len(rows)} businesses have a status or notes saved on the dashboard (combined/dashboard-notes.csv); "
          f"each is in dashboard-notes.csv of the runs that hold it: {', '.join(reached) or 'none'}")
    for folder_ in folders:
        rebuild(folder_)
    if (combined / "leads-final.csv").is_file():
        rebuild(home, "--combined")
    return [(combined / "notes.csv", combined / "leads-final.csv", None)] + workbooks


def write_notes(path: Path, rows: list, keep: bool = False) -> None:
    """dashboard-notes.csv. keep: the entries already there for other businesses stay, and for one business the
    newer entry wins (a run's notes from its own dashboard, before it joined, are not lost)."""
    found = {}
    for row in read_rows(path) if keep else []:
        found[row.get("key", "")] = row
    for row in rows:
        if row["key"] not in found or found[row["key"]].get("updated_at", "") <= row.get("updated_at", ""):
            found[row["key"]] = row
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=NOTE_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(found.values())


def rebuild(run: Path, *flags) -> None:
    """The run's workbook (or with --combined, the joined list's), when there is a final list to build it from."""
    if not flags and not (run / "leads-final.csv").is_file():
        return
    made = subprocess.run([sys.executable, str(SCRIPTS / "export_xlsx.py"), str(run), *flags], capture_output=True,
                          text=True)
    print(made.stdout.strip() if made.returncode == 0 else
          f"The {'combined ' if flags else ''}workbook was not rebuilt: " + made.stderr.strip())


def read_rows(path: Path) -> list:
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def doc_id_of(key: str) -> str:
    """The saved row's id for a business key, as the page makes it (app-2.js, workId)."""
    return re.sub(r"[^A-Za-z0-9_.:@+-]", lambda m: "~" + format(ord(m.group(0)), "x") + "~", key)


def business_of(final: Path, key: str) -> str:
    """notes.csv keys a list of one row per location by location: the dashboard keys by business. final: the
    leads-final.csv the notes.csv keys come from."""
    for row in read_rows(final):
        if key in (row.get("location_key"), row.get("business_key")):
            return row.get("business_key") or key
    return key


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help="keep a new dashboard with the run")
    p.add_argument("run")
    p.add_argument("--slug", required=True)
    p.add_argument("--url", required=True)
    p.set_defaults(fn=cmd_setup)
    p = sub.add_parser("page", help="the page files to write")
    p.add_argument("run")
    p.add_argument("--stored", help="db_list of the collection files, saved with as_file")
    p.set_defaults(fn=cmd_page)
    p = sub.add_parser("sync", help="the files changed since the last upload")
    p.add_argument("run")
    p.add_argument("--stage", help="the folder to copy them into for upload_asset (default: the working folder)")
    p.set_defaults(fn=cmd_sync)
    p = sub.add_parser("record", help="after the upload: the dataset writes")
    p.add_argument("run")
    p.add_argument("--urls", required=True)
    p.add_argument("--datasets", help="db_list of the collection datasets, saved with as_file")
    p.add_argument("--over", action="store_true", help="the run is over: mark its files fixed")
    p.set_defaults(fn=cmd_record)
    p = sub.add_parser("cleanup", help="the replaced uploads, to delete with the user's yes")
    p.add_argument("run")
    p.set_defaults(fn=cmd_cleanup)
    p = sub.add_parser("notes", help="the dashboard's saved status and notes into the run")
    p.add_argument("run")
    p.add_argument("--worked", required=True, help="db_list of the collection data/worked, saved with as_file")
    p.set_defaults(fn=cmd_notes)
    args = parser.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
