#!/usr/bin/env python3
"""Fill a lead-finder config with every setting the template has, so none is hidden by being left out.

    python3 config_fill.py CONFIG [--template PATH] [--write]

Prints the filled config, or with --write writes it over CONFIG and prints one line saying what was added. The
template defaults to ../references/config-template.toml beside this script. In code: fill(text, template) gives the
filled text, and missing_settings(text, template) the dotted paths fill would add.

What fill adds:

- A setting is an uncommented `key = value` line in one of the template's [tables], with its trailing `# note`,
  the indented comment lines under it that carry the note on (see request_words), and the column-0 comment lines
  right above it with no blank line between (see expand), which introduce it.
- A setting the config leaves out is added in its table with the template's value and note, where the template
  places it: after the nearest earlier template setting the config has, else before the nearest later one, else
  at the end of the table.
- A table the config leaves out is added whole, with the comment block right above its header, after the nearest
  earlier template table the config has (and the config's own sub-tables of it, such as [[run.slices]]), else
  before the nearest later one, else at the end.
- A comment block the config already has word for word is not added a second time.

What it leaves alone:

- Everything the config has: its values, comments, order, blank lines, and its own keys and tables. Every value
  the config had reads the same after; fill checks this, and raises ValueError rather than return a config that
  does not.
- Commented examples in the template (`# [[run.slices]]`, `# based_on = ...`). An uncommented [[array of tables]]
  in the template is an example entry, not a setting, so it is not added either, and a config's own [[...]]
  entries are never filled.
- The template's top-level keys. `name` names the search (left out, the config's file name does), so its template
  value is a placeholder, not a default.
- A table the config writes inline (`budget = { searches = 5 }`) or with dotted keys: TOML closes those to more
  keys, so filling one would mean rewriting the config's own line.

Filling a filled config changes nothing. Standard library only (tomllib, Python 3.11 or later).
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 or earlier
    try:
        import tomli as tomllib  # type: ignore
    except ModuleNotFoundError:
        tomllib = None

TEMPLATE = Path(__file__).resolve().parent.parent / "references" / "config-template.toml"
BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
EXIT_BAD = 2


# ---------------------------------------------------------------- reading TOML lines

@dataclass
class Entry:
    """One top-level piece of a TOML text: a header, a key with its whole value, a comment, a blank or other line."""
    kind: str
    start: int
    end: int
    path: tuple = ()
    array: bool = False


@dataclass
class Item:
    """A key line in a table, with its value, the indented comment lines that carry its note on, and the column-0
    comment lines right above it (from lead to start)."""
    key: str
    lead: int
    start: int
    end: int
    gap: bool = False  # a blank line sits between it and the item or header before it


@dataclass
class Table:
    path: tuple
    array: bool
    header: int   # the header's line, or -1 for the top-level table
    lead: int     # where the comment block right above the header starts (the header's line when it has none)
    items: list = field(default_factory=list)


def key_path(line: str, pos: int) -> tuple:
    """A dotted key at line[pos:], as (segments, index just after it and the spaces after it), or (None, pos)."""
    parts, i, n = [], pos, len(line)
    while True:
        while i < n and line[i] in " \t":
            i += 1
        if line.startswith('"', i):
            j = i + 1
            while j < n and line[j] != '"':
                j += 2 if line[j] == "\\" else 1
            if j >= n:
                return None, pos
            try:
                parts.append(json.loads(line[i:j + 1]))
            except ValueError:
                parts.append(line[i + 1:j])
            i = j + 1
        elif line.startswith("'", i):
            j = line.find("'", i + 1)
            if j < 0:
                return None, pos
            parts.append(line[i + 1:j])
            i = j + 1
        else:
            m = BARE_KEY.match(line, i)
            if not m:
                return None, pos
            parts.append(m.group())
            i = m.end()
        while i < n and line[i] in " \t":
            i += 1
        if line.startswith(".", i):
            i += 1
            continue
        return parts, i


def value_end(lines: list, i: int, pos: int) -> int:
    """The last line of a value that starts at lines[i][pos:]: arrays, inline tables and multi-line strings may run
    over several lines. Brackets inside strings and comments don't count."""
    depth, quote = 0, ""
    while True:
        line, j = lines[i], pos
        while j < len(line):
            ch = line[j]
            if quote in ('"""', "'''"):
                if quote == '"""' and ch == "\\":
                    j += 2
                    continue
                if line.startswith(quote, j):
                    run = len(line[j:]) - len(line[j:].lstrip(quote[0]))
                    j += min(run, 5)  # up to two quotes may end the text just before the closing three
                    quote = ""
                    continue
                j += 1
            elif line.startswith('"""', j) or line.startswith("'''", j):
                quote = line[j:j + 3]
                j += 3
            elif ch == '"':
                j += 1
                while j < len(line) and line[j] != '"':
                    j += 2 if line[j] == "\\" else 1
                j += 1
            elif ch == "'":
                close = line.find("'", j + 1)
                j = len(line) if close < 0 else close + 1
            elif ch == "#":
                break
            else:
                depth += ch in "[{"
                depth -= ch in "]}"
                j += 1
        if (depth <= 0 and not quote) or i + 1 >= len(lines):
            return i
        i, pos = i + 1, 0


def scan(lines: list) -> list:
    """The text's top-level entries in order; a key entry spans its whole value."""
    entries, i = [], 0
    while i < len(lines):
        line, stripped = lines[i], lines[i].strip()
        if not stripped:
            entries.append(Entry("blank", i, i))
        elif stripped.startswith("#"):
            entries.append(Entry("comment", i, i))
        else:
            if stripped.startswith("["):
                array = stripped.startswith("[[")
                path, j = key_path(line, line.index("[") + (2 if array else 1))
                if path is not None and line.startswith("]]" if array else "]", j):
                    entries.append(Entry("header", i, i, tuple(path), array))
                    i += 1
                    continue
            path, j = key_path(line, 0)
            if path is not None and line.startswith("=", j):
                end = value_end(lines, i, j + 1)
                entries.append(Entry("key", i, end, tuple(path)))
                i = end + 1
                continue
            entries.append(Entry("other", i, i))
        i += 1
    return entries


def lead_of(entries: list, n: int, lines: list) -> int:
    """Where the column-0 comment lines right above entry n start (entry n's own line when there are none)."""
    k = n
    while k > 0 and entries[k - 1].kind == "comment" and lines[entries[k - 1].start].startswith("#"):
        k -= 1
    return entries[k].start


def tables_of(lines: list) -> list:
    """The text's tables in file order, the top-level one first, each with its key items."""
    entries = scan(lines)
    tables = [Table((), False, -1, 0)]
    for n, e in enumerate(entries):
        if e.kind == "header":
            tables.append(Table(e.path, e.array, e.start, lead_of(entries, n, lines)))
        elif e.kind == "key":
            end, m = e.end, n + 1
            while m < len(entries) and entries[m].kind == "comment" and lines[entries[m].start][:1] in " \t":
                end, m = entries[m].end, m + 1
            table = tables[-1]
            lead = lead_of(entries, n, lines)
            before = table.items[-1].end if table.items else table.header
            gap = any(not lines[k].strip() for k in range(before + 1, lead))
            table.items.append(Item(e.path[0], lead, e.start, end, gap))
    return tables


def under(path: tuple, parent: tuple) -> bool:
    return len(path) > len(parent) and path[:len(parent)] == parent


def split_text(text: str) -> list:
    body = text[:-1] if text.endswith("\n") else text
    return body.split("\n") if body else []


def dotted(path: tuple) -> str:
    return ".".join(p if BARE_KEY.fullmatch(p) else json.dumps(p) for p in path)


# ---------------------------------------------------------------- the template's settings

@dataclass
class Setting:
    key: str
    lead: list    # the comment lines that introduce it
    body: list    # its key line, value lines and note lines
    gap: bool


@dataclass
class Section:
    path: tuple
    lead: list    # the comment block right above the header
    header: str
    settings: list


def template_sections(template: str) -> list:
    """The template's tables and their settings, in its order. Arrays of tables, and tables inside them, are
    examples rather than settings and are left out, as is the top-level table."""
    lines = split_text(template)
    sections, arrays = [], []
    for table in tables_of(lines)[1:]:
        if table.array:
            arrays.append(table.path)
        if table.array or any(table.path == a or under(table.path, a) for a in arrays):
            continue
        settings = [Setting(it.key, lines[it.lead:it.start], lines[it.start:it.end + 1], it.gap)
                    for it in table.items]
        sections.append(Section(table.path, lines[table.lead:table.header], lines[table.header], settings))
    return sections


# ---------------------------------------------------------------- filling

def toml():
    if tomllib is None:
        raise RuntimeError("config_fill needs Python 3.11 or later (tomllib)")
    return tomllib


def value_at(data: dict, path: tuple):
    node = data
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def keeps(new, old) -> bool:
    """Every key `old` has is in `new` with the same value; `new` may have more keys in its tables."""
    if isinstance(old, dict):
        return isinstance(new, dict) and all(k in new and keeps(new[k], v) for k, v in old.items())
    return new == old


def header_fits(text: str, path: tuple) -> bool:
    """A [path] header can be added: the config doesn't already define that table inline or with dotted keys."""
    try:
        toml().loads(text + f"\n[{dotted(path)}]\n")
        return True
    except toml().TOMLDecodeError:
        return False


def after_table(tables: list, i: int, template_paths: set, lines: list) -> int:
    """Where a table goes that follows tables[i]: after its last line, and after the config's own sub-tables of it
    that come next, ahead of the blank lines and comment block that lead into the next table."""
    table, k = tables[i], i + 1
    while k < len(tables) and under(tables[k].path, table.path) and tables[k].path not in template_paths:
        k += 1
    last = (tables[k].lead if k < len(tables) else len(lines)) - 1
    while last > table.header and not lines[last].strip():
        last -= 1
    return last + 1


def plan(text: str, template: str) -> tuple:
    """The config's lines, what to insert before each line index, and the dotted paths of the settings added."""
    data = toml().loads(text)
    lines = split_text(text)
    have = {line.strip() for line in lines}

    def lead(block: list) -> list:
        return [] if block and all(line.strip() in have for line in block) else block

    sections = template_sections(template)
    template_paths = {s.path for s in sections}
    tables = tables_of(lines)
    found = {t.path: n for n, t in enumerate(tables) if t.path and not t.array}
    inserts, added, placed = {}, [], {}

    for s_index, section in enumerate(sections):
        if section.path in found:
            n = found[section.path]
            table = tables[n]
            node = value_at(data, section.path)
            items = {}
            for it in table.items:
                first = items.get(it.key, (it.lead, it.end))[0]
                items[it.key] = (first, it.end)
            put = {}
            for k, setting in enumerate(section.settings):
                if setting.key in node:
                    continue
                pos = None
                for earlier in reversed(section.settings[:k]):
                    if earlier.key in put:
                        pos = put[earlier.key]
                    elif earlier.key in items:
                        pos = items[earlier.key][1] + 1
                    if pos is not None:
                        break
                if pos is None:
                    pos = next((items[s.key][0] for s in section.settings[k + 1:] if s.key in items), None)
                if pos is None:
                    pos = table.items[-1].end + 1 if table.items else table.header + 1
                inserts.setdefault(pos, []).append(("setting", lead(setting.lead) + setting.body))
                put[setting.key] = pos
                added.append(dotted(section.path + (setting.key,)))
            placed[section.path] = after_table(tables, n, template_paths, lines)
            continue

        node = value_at(data, section.path)
        if not header_fits(text, section.path):
            continue  # set inline or with dotted keys: left as the config wrote it
        missing = [s for s in section.settings if not (isinstance(node, dict) and s.key in node)]
        block = lead(section.lead) + [section.header]
        for k, setting in enumerate(missing):
            block += ([""] if setting.gap and k else []) + lead(setting.lead) + setting.body
        pos = next((placed[s.path] for s in reversed(sections[:s_index]) if s.path in placed), None)
        if pos is None:
            pos = next((tables[found[s.path]].lead for s in sections[s_index + 1:] if s.path in found), len(lines))
        inserts.setdefault(pos, []).append(("table", block))
        placed[section.path] = pos
        added += [dotted(section.path + (s.key,)) for s in missing]
    return lines, inserts, added


def render(lines: list, inserts: dict) -> str:
    out = []
    for pos in range(len(lines) + 1):
        # Settings added at a line belong to the table above it, so they go ahead of any table added there.
        chunks = sorted(inserts.get(pos, []), key=lambda chunk: chunk[0] == "table")
        for kind, block in chunks:
            if kind == "table" and out and out[-1].strip():
                out.append("")
            out.extend(block)
        if chunks and chunks[-1][0] == "table" and pos < len(lines) and lines[pos].strip():
            out.append("")
        if pos < len(lines):
            out.append(lines[pos])
    return "\n".join(out) + "\n"


def fill(text: str, template: str) -> str:
    """The config with every template setting it leaves out added, with the template's value and note."""
    lines, inserts, _ = plan(text, template)
    if not inserts:
        return text
    filled = render(lines, inserts)
    try:
        after = toml().loads(filled)
    except toml().TOMLDecodeError as exc:
        raise ValueError(f"filling this config would break it ({exc}); it is left as it is") from exc
    if not keeps(after, toml().loads(text)):
        raise ValueError("filling this config would change a value it has; it is left as it is")
    return filled


def missing_settings(text: str, template: str) -> list:
    """The dotted paths of the template settings the config leaves out that fill adds, in the template's order."""
    return plan(text, template)[2]


# ---------------------------------------------------------------- command

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="config_fill", description="Add every template setting a lead-finder "
                                     "config leaves out, with its default and note, keeping what the config has.")
    parser.add_argument("config", help="the TOML config to fill")
    parser.add_argument("--template", default=str(TEMPLATE), help="the template (default: %(default)s)")
    parser.add_argument("--write", action="store_true", help="write the filled config in place instead of printing it")
    args = parser.parse_args(argv)
    path, template_path = Path(args.config).expanduser(), Path(args.template).expanduser()
    for p in (path, template_path):
        if not p.is_file():
            print(f"error: no file at {p}", file=sys.stderr)
            return EXIT_BAD
    if path.suffix.lower() != ".toml":
        print(f"error: {path} is not a .toml config; only TOML configs are filled", file=sys.stderr)
        return EXIT_BAD
    text, template = path.read_text(encoding="utf-8"), template_path.read_text(encoding="utf-8")
    try:
        added = missing_settings(text, template)
        filled = fill(text, template)
    except (ValueError, RuntimeError) as exc:  # TOMLDecodeError is a ValueError
        print(f"error: {path}: {exc}", file=sys.stderr)
        return EXIT_BAD
    if not args.write:
        sys.stdout.write(filled)
    elif filled == text:
        print(f"already has every setting: {path}")
    else:
        path.write_text(filled, encoding="utf-8")
        print(f"filled: {path} ({len(added)} settings added: {', '.join(added)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
