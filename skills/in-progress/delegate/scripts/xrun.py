#!/usr/bin/env python3
"""xrun.py: run one agent as a detached CLI process of a harness (claude, codex, agy, grok).

The process route needs macOS or Linux: on Windows, run it inside WSL. launch, wait, result, resume and cancel rely on
POSIX process groups and refuse to run on Windows itself; models only reads each CLI's listing and is not refused.
Each CLI must be on PATH and signed in with a login it stores itself: the process gets only the ENV_NAMES allowlist,
which holds no credential variable, so a key or provider setting held only in the environment never reaches it and
the run ends in the failure class auth.

Verbs: launch, wait, result, resume, cancel, models. Each launch gets <ao run folder>/xrun/<agent>-<n>/ (mode 0700),
where the ao run folder holds the folders of the task's task_file and status_file. Python 3.9+, standard library only.
Exit 0 on success, 1 when a wait times out or a cancel finds nothing running, 2 with one stderr line on a refusal.
launch refuses a bypass or structured-output flag, a harness outside this skill's providers, agy read-only without
--sacrificial, agy or grok without --connectors-live, a grok writer whose status folder lies outside its sandbox's
write roots, a workdir or run folder holding a quote, backtick, $, \\ or newline, and --sacrificial on a task whose
workdir is not an absolute existing folder or whose spawn_file's task block differs from its task file. --sacrificial
moves the task's path fields into the copy, tells the agent to map its text, and saves the task and spawn file there.
"""
from __future__ import annotations

import argparse, json, os, re, shutil, signal, subprocess, sys, time, uuid  # noqa: E401
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS_JSON = HERE.parent / "config" / "models.json"  # this skill's providers: the harnesses it may launch
SIBLING_AO = HERE / "ao.py"
AGY_ARGV_MAX = 30000  # bytes; a longer agy prompt goes to stdin as stream-json
PROMPT_ARG = "--print=@prompt.md"  # the wrapper puts --print=<the prompt text> here
# The child's whole environment: the shell basics and the variables that point a CLI at its own config folder. No
# credential variable passes, so each CLI signs in with a login it stores itself.
ENV_NAMES = ("PATH", "HOME", "SHELL", "LANG", "LC_ALL", "TMPDIR", "TERM", "USER", "CODEX_HOME", "CLAUDE_CONFIG_DIR")
BANNED = ("--dangerously-skip-permissions", "--dangerously-bypass-approvals-and-sandbox", "bypassPermissions",
          "--json-schema", "--output-schema")
EFFORT_SUFFIXES = ("low", "medium", "high", "xhigh", "max")
GROK_TEMP_ROOTS = ("/tmp", "/var/tmp")  # with the launch root and $TMPDIR, what grok --sandbox workspace writes
POLL_S = 0.2
KILL_WAIT_S = 5.0  # seconds cancel waits for a process group to go after SIGKILL
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
JSON_FENCE_RE = re.compile(r"```json[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)
RETURN_STATUSES = ("done", "blocked", "partial")
RETURN_REQUIRED = ("schema_version", "kind", "agent", "status", "did", "files", "assumed", "next")
RATE_LIMIT = [re.compile(p, re.I) for p in (r"\brate[- ]?limit", r"\bquota (exceeded|exhausted)\b", r"\busage limit\b",
                                            r"\b429\b", r"\btoo many requests\b")]
AUTH_FAIL = [re.compile(p, re.I) for p in (r"\bnot logged in\b", r"\b(unauthori[sz]ed|authentication failed)\b",
                                           r"\bfailed to authenticate\b", r"\b(oauth |session )?(session |token )?expired\b",
                                           r"\b401\b", r"\bplease (run )?.{0,20}login\b")]
# Appended after the packaged message, which ends with the </task> element: the reader's to a launch whose task scope is
# empty, which is read-only whatever --fs says and has no threshold, the writer's to every other, whose status lines
# others wait on; {copy}: COPY_LINE.
PREAMBLE_READER = """\
## Running detached

- You run detached under `{program}` in `{root}`: a process the orchestrating chat does not own, so nobody reads your turn while it runs.
{copy}- You have no message channel. Treat `report_to` as null whatever the task says: send no notices, and put every question in a return whose `status` is `blocked`, with its `asks`. The orchestrator answers by resuming your session.
- Your return is the last fenced json block of your final message. Write nothing after it.
- Append status lines through the task's `ao_script`. When `python3` is missing from your PATH or your sandbox denies the append, note that in one line of your return's `did`, append nothing further, and carry on: a refused append is never a blocker, and your return carries your progress.
- Read no other agent's status file.
"""
PREAMBLE_WRITER = """\
## Running detached

- You run detached under `{program}` in `{root}`: a process the orchestrating chat does not own, so nobody reads your turn while it runs.
{copy}- You have no message channel. Treat `report_to` as null whatever the task says: send no notices, and put every question in a return whose `status` is `blocked`, with its `asks`. The orchestrator answers by resuming your session.
- Your return is the last fenced json block of your final message. Write nothing after it.
- Append status lines through the task's `ao_script`: the orchestrator reads them to know when your work is ready. When an append is refused, by your sandbox, a permission rule or a missing `python3`, return `blocked` with an ask whose `trigger` is `permission`, naming the refused command and its error.
- Read no other agent's status file.
"""
COPY_LINE = ("- Your task names `{original}`, and you work in `{root}`, its copy: read every path under `{original}` in "
             "the task's text as the same path under `{root}`, and keep its `status_file` as written.\n")
UNSAFE = "'\"`$\\\n"  # a path holding one breaks a command that names it, or the line that tells the agent the mapping
TASK_OPEN, TASK_CLOSE = "<task>\n```json\n", "\n```\n</task>"  # how ao.py package frames the task block

class Refusal(Exception):
    """One line for stderr; the command exits 2."""

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def read_text(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

def loads(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None

def read_json(path):
    return loads(read_text(path) or "null")

def write_json(path, value) -> None:
    """Atomic, so a reader never sees half a file."""
    with open(f"{path}.tmp", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    os.replace(f"{path}.tmp", path)

def emit(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False), flush=True)

def json_lines(text: str) -> list:
    return [value for value in map(loads, text.splitlines()) if isinstance(value, dict)]

def json_object(text: str) -> dict:
    """The whole text as one JSON object, else its last line that is one."""
    value = loads(text)
    return value if isinstance(value, dict) else (json_lines(text) or [{}])[-1]

# ------------------------------------------------- harness tables: argv, from c: model, effort, writable, live
# (connectors), root, run, status_dir, ao, agent, layers, session (minted), resume (parked session id), prompt_bytes.
def claude_argv(c: dict) -> list:
    argv = ["claude", "-p"] + (["--resume", c["resume"]] if c["resume"] else [])
    argv += ["--output-format", "json", "--model", c["model"]] + (["--effort", c["effort"]] if c["effort"] else [])
    argv += [] if c["resume"] else ["--session-id", c["session"]]
    argv += ["--permission-mode", "acceptEdits" if c["writable"] else "plan", "--permission-prompts", "none"]
    if c["writable"]:
        argv += (["--allowedTools", f"Bash(python3 {c['ao']} status append *)"] if c["ao"] else [])
        argv += ["--add-dir", c["status_dir"]]
    argv += ["--disallowedTools", "Agent"] if c["layers"] <= 0 else []
    argv += [] if c["live"] else ["--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}']
    return argv + ([] if c["resume"] else ["--name", c["agent"]])

def codex_argv(c: dict) -> list:
    argv = ["codex", "exec"] + (["resume", c["resume"]] if c["resume"] else []) + ["--json"]
    argv += [] if c["live"] else ["--ignore-user-config"]
    argv += ["-m", c["model"]] + (["-c", f'model_reasoning_effort="{c["effort"]}"'] if c["effort"] else [])
    argv += ["-c", 'approval_policy="never"']
    mode = "workspace-write" if c["writable"] else "read-only"
    if c["resume"]:  # resume takes no -s, -C or --add-dir
        argv += ["-c", f'sandbox_mode="{mode}"', "--skip-git-repo-check"]
    else:
        argv += ["-s", mode, "-C", c["root"], "--skip-git-repo-check"] + (["--add-dir", c["status_dir"]] if c["writable"] else [])
    return argv + ["-o", os.path.join(c["run"], "final.md"), "-"]

def agy_argv(c: dict) -> list:
    stream = c["prompt_bytes"] > AGY_ARGV_MAX
    argv = ["agy", "--print=" if stream else PROMPT_ARG] + (["--conversation", c["resume"]] if c["resume"] else [])
    argv += ["--input-format", "stream-json", "--output-format", "stream-json"] if stream else ["--output-format", "json"]
    argv += ["--model", c["model"], "--mode", "accept-edits", "--add-dir", c["root"], "--add-dir", c["status_dir"]]
    return argv + ["--log-file", os.path.join(c["run"], "agy.log"), "--print-timeout", "0"]

def grok_argv(c: dict) -> list:
    argv = ["grok", "--prompt-file", os.path.join(c["run"], "prompt.md"), "--verbatim"]
    argv += ["-r", c["resume"]] if c["resume"] else ["--session-id", c["session"]]
    argv += ["--cwd", c["root"], "--model", c["model"]] + (["--reasoning-effort", c["effort"]] if c["effort"] else [])
    argv += ["--output-format", "json", "--sandbox", "workspace" if c["writable"] else "read-only"]
    argv += ["--no-subagents"] if c["layers"] <= 0 else []
    if c["writable"]:
        return argv + ["--always-approve"]  # with a sandbox profile: containment, not a bypass
    return argv + (["--allow", f"Bash(python3 {c['ao']} *)"] if c["ao"] else [])

# ------------------------------------------------- harness tables: output (final_text, session_id, error, usage...)
def model_keys(o: dict):
    return sorted(o["modelUsage"]) if isinstance(o.get("modelUsage"), dict) and o["modelUsage"] else None

def parse_claude(out: str, run: str) -> dict:
    o = json_object(out)
    error = None
    if o.get("is_error"):  # an unknown model reads subtype success, so is_error decides
        status = o.get("api_error_status")
        error = (f"api_error_status {status}: " if status else "") + str(o.get("result") or "is_error")
    return {"final_text": o.get("result"), "session_id": o.get("session_id"), "error": error, "usage": o.get("usage"),
            "cost_usd": o.get("total_cost_usd"), "model_proof": model_keys(o)}

def parse_codex(out: str, run: str) -> dict:
    found = dict(final_text=None, session_id=None, error=None, usage=None, cost_usd=None, model_proof=None)
    for event in json_lines(out):
        kind, item = event.get("type"), event.get("item")
        if kind == "thread.started":
            found["session_id"] = event.get("thread_id")
        elif kind == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
            found["final_text"] = item.get("text")
        elif kind == "turn.completed":
            found["usage"] = event.get("usage")
        elif kind in ("turn.failed", "error"):
            detail = event.get("error") if isinstance(event.get("error"), dict) else {}
            found["error"] = detail.get("message") or event.get("message") or kind
    found["final_text"] = found["final_text"] or read_text(os.path.join(run, "final.md")) or None
    return found

def parse_agy(out: str, run: str) -> dict:
    o = json_object(out)
    for event in json_lines(out):  # under stream-json the result event holds the same object
        if event.get("event") == "result" and isinstance(event.get("result"), dict):
            o = event["result"]
    status = o.get("status")
    log = re.search(r"Resolving model (\S+).*?label=\"([^\"]*)\"", read_text(os.path.join(run, "agy.log")), re.S)
    return {"final_text": o.get("response"), "session_id": o.get("conversation_id") or None,
            "error": o.get("error") or (f"status {status}" if status and status != "SUCCESS" else None),
            "usage": o.get("usage"), "cost_usd": None, "model_proof": [log.group(2)] if log else None}

def parse_grok(out: str, run: str) -> dict:
    o = json_object(out)  # a successful run carries no error key
    return {"final_text": o.get("text"), "session_id": o.get("sessionId"), "error": o.get("error"),
            "usage": o.get("usage"), "cost_usd": o.get("total_cost_usd"), "model_proof": model_keys(o)}

# contain: the containment achieved, as (read-only, writable, connectors off, connectors live); None where launch refuses.
HARNESSES = {
    "claude": {"argv": claude_argv, "parse": parse_claude, "stdin": "prompt", "mint": True, "program": "claude -p",
               "contain": ("plan-mode", "accept-edits", "off", "connectors live")},
    "codex": {"argv": codex_argv, "parse": parse_codex, "stdin": "prompt", "mint": False, "program": "codex exec",
              "contain": ("read-only", "workspace-write", "user connectors off, built-ins remain", "connectors live")},
    "agy": {"argv": agy_argv, "parse": parse_agy, "stdin": None, "mint": False, "program": "agy --print",
            "contain": (None, "accept-edits", None, "connectors live")},
    "grok": {"argv": grok_argv, "parse": parse_grok, "stdin": None, "mint": True, "program": "grok --prompt-file",
             "contain": ("read-only", "workspace", None, "connectors live")},
}

# ------------------------------------------------- the return
def _return_object(body: str):
    value = loads(body)
    return value if isinstance(value, dict) and value.get("kind") == "return" else None

def extract_return(final_text):
    """The last fenced json block that parses to an object with kind "return", else the whole text when it is one."""
    if not isinstance(final_text, str) or not final_text:
        return None
    for body in reversed(JSON_FENCE_RE.findall(final_text)):
        found = _return_object(body.strip())
        if found is not None:
            return found
    whole = final_text.strip()
    if whole.startswith("{") and whole.endswith("}"):
        return _return_object(whole)
    return None

def local_return_errors(value: dict) -> list:
    """The protocol's main return rules, for when ao.py cannot run."""
    errors = [f"/{key}: required" for key in RETURN_REQUIRED if key not in value]
    if "schema_version" in value and value.get("schema_version") != 1:
        errors.append("/schema_version: must be 1")
    if "agent" in value and not isinstance(value.get("agent"), str):
        errors.append("/agent: must be a string")
    status = value.get("status")
    if "status" in value and status not in RETURN_STATUSES:
        errors.append(f"/status: {status!r} is not one of {', '.join(RETURN_STATUSES)}")
    for key in ("did", "assumed"):
        if key in value and not (isinstance(value[key], list) and all(isinstance(i, str) for i in value[key])):
            errors.append(f"/{key}: must be a list of strings")
    files = value.get("files")
    if "files" in value and not (isinstance(files, list) and all(isinstance(i, str) and i.startswith("/") for i in files)):
        errors.append("/files: must be a list of absolute paths")
    if "next" in value and value.get("next") is not None and not isinstance(value.get("next"), str):
        errors.append("/next: must be a string or null")
    asks = value.get("asks")
    if status == "blocked" and not (isinstance(asks, list) and asks):
        errors.append("/asks: status is blocked but asks is missing or empty")
    if status in ("done", "partial") and isinstance(asks, list) and asks:
        errors.append("/asks: only a blocked return carries asks")
    return errors

def ao_check(ao_script, value: dict):
    """`python3 ao.py check -` on one message: [] when valid, its error lines, or None when ao.py cannot run."""
    if not ao_script or not os.path.isfile(ao_script):
        return None
    try:
        done = subprocess.run([sys.executable or "python3", ao_script, "check", "-"], capture_output=True, timeout=60,
                              input=json.dumps(value, ensure_ascii=False).encode("utf-8"))
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0:
        return []
    errors = done.stderr.decode("utf-8", "replace").strip()
    if done.returncode == 1 and errors.startswith("ao.py:"):
        return [line[:500] for line in errors.splitlines() if line.strip()][:10]
    return None

def check_message(value: dict, ao_script, local) -> tuple:
    """(errors, checked_by): the task's ao.py, else the one beside this script, else the local rules."""
    for script in (ao_script, str(SIBLING_AO)):
        errors = ao_check(script, value)
        if errors is not None:
            return errors, "ao.py check"
    return local(value), "xrun.py"

def classify(exit_code, error, final_text, stderr: str) -> str:
    """The failure class of an ended run with no valid return. stderr counts on a nonzero exit, and on a clean exit only
    when the output says nothing, since a clean exit's stderr can hold unrelated diagnostics."""
    text = "\n".join(str(part) for part in (error, final_text) if part)
    source = text + "\n" + stderr if exit_code != 0 or not text.strip() else text
    for name, patterns in (("rate_limit", RATE_LIMIT), ("auth", AUTH_FAIL)):
        if any(p.search(source) for p in patterns):
            return name
    return "exit" if exit_code != 0 or error else "no_return"

# ------------------------------------------------- launch folders and processes
def pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)  # signal 0 only asks whether the process exists
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # it exists, under another user
    return True

def group_alive(pgid) -> bool:
    """Whether any process remains in the process group pgid."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True

def own_group(pid, ended: bool) -> bool:
    """The wrapper's process group still has members: the running wrapper at the head of the session it started, or
    descendants it left, since no pid is reused while its group lives. Once exit.json exists, a live pid is another's."""
    if not isinstance(pid, int) or pid <= 0 or not group_alive(pid):
        return False
    try:
        return os.getsid(pid) == pid and not ended
    except ProcessLookupError:
        return True
    except OSError:
        return False

def moved(path, workdir: str, copy: str):
    """path in the copy when it is the workdir or lies under it by path components, normalised or with both resolved;
    else path as written, a sibling or a '..' that leaves the workdir included."""
    if isinstance(path, str) and os.path.isabs(path):
        for how in (os.path.normpath, os.path.realpath):
            value, base = how(path), how(workdir)
            if value == base or value.startswith(base.rstrip(os.sep) + os.sep):
                return os.path.normpath(os.path.join(copy, value[len(base):].lstrip(os.sep)))
    return path

def move_fields(value: dict, keys, workdir: str, copy: str) -> dict:
    """value with each field in keys, a path or a list of paths or of {"path": ...} objects, moved by moved(); every
    other field, free text included, stays as written."""
    def move(item):
        return dict(item, path=moved(item["path"], workdir, copy)) if isinstance(item, dict) and "path" in item \
            else moved(item, workdir, copy)
    return dict(value, **{k: [move(i) for i in value[k]] if isinstance(value[k], list) else move(value[k])
                          for k in keys if k in value})

def run_state(run: str, launch: dict) -> str:
    ended = read_json(os.path.join(run, "exit.json"))
    if isinstance(ended, dict):
        return "cancelled" if ended.get("cancelled") else "exited"
    if pid_alive(launch.get("wrapper_pid")):
        return "running"
    return "exited" if os.path.exists(os.path.join(run, "exit.json")) else "lost"

def next_run_dir(folder: str, agent: str) -> str:
    n = 1
    while os.path.exists(os.path.join(folder, "xrun", f"{agent}-{n}")):
        n += 1
    return os.path.join(folder, "xrun", f"{agent}-{n}")

def resolve(ref: str, run_folder) -> str:
    """A launch folder from the run_dir launch printed, or from a route id under --run-folder."""
    for candidate in [ref] + ([os.path.join(run_folder, "xrun", ref)] if run_folder else []):
        if os.path.isfile(os.path.join(candidate, "launch.json")):
            return os.path.abspath(candidate)
    raise Refusal(f"{ref}: no launch.json there; pass the run_dir launch printed, or the route id with --run-folder")

def providers() -> set:
    data = read_json(MODELS_JSON)
    found = data.get("providers") if isinstance(data, dict) else None
    return set(found) if isinstance(found, dict) else set()

def prepare(o: dict, prompt: str) -> dict:
    """Refuse what the launch rules forbid, then build the argv and the launch record."""
    harness = o["harness"]
    if harness not in HARNESSES:
        raise Refusal(f"--harness {harness}: not one of {', '.join(HARNESSES)}")
    if harness not in providers():
        raise Refusal(f"{harness} is not among the providers in this skill's {MODELS_JSON}, so this skill does not launch it")
    if harness == "agy" and o["fs"] == "read-only" and not o["sacrificial"]:
        raise Refusal("agy has no read-only mode: pass --sacrificial to run writable in a copy, or --fs workspace-write")
    if harness in ("agy", "grok") and not o["connectors_live"]:  # neither has a proven per-run connector switch
        raise Refusal(f"{harness} has no proven way to turn connectors off per run: pass --connectors-live once the plan "
                      "shows 'connectors live' on this agent and the user's go covers it")
    writable = o["fs"] == "workspace-write" or o["sacrificial"]
    if harness == "grok" and writable:  # a reader's status lines are not counted on, so only a writer is checked
        status = os.path.realpath(o["status_dir"])
        roots = [os.path.realpath(p) for p in (o["root"],) + GROK_TEMP_ROOTS + (os.environ.get("TMPDIR"),) if p]
        if not any(status == r or status.startswith(r.rstrip(os.sep) + os.sep) for r in roots):
            raise Refusal(f"the status folder {status} lies outside what grok --sandbox workspace writes "
                          f"({', '.join(roots)}): put the run folder under /tmp")
    spec = HARNESSES[harness]
    c = dict(model=o["model"], effort=o["effort"], writable=writable,
             live=o["connectors_live"], root=o["root"], run=o["run"], status_dir=o["status_dir"], ao=o["ao_script"],
             agent=o["agent"], layers=o["layers_below"], resume=o.get("resume"), prompt_bytes=len(prompt.encode("utf-8")),
             session=str(uuid.uuid4()) if spec["mint"] and not o.get("resume") else None)
    argv = spec["argv"](c)
    for token in argv:
        if any(token == flag or token.startswith(flag + "=") for flag in BANNED):
            raise Refusal(f"refused: the argv holds {token!r}, a bypass or structured-output flag xrun.py never passes")
    read_only, writable, off, live = spec["contain"]
    containment = {"filesystem": "sacrificial-copy" if o["sacrificial"] else (writable if c["writable"] else read_only),
                   "tools": live if o["connectors_live"] else off, "env": "minimal"}
    keys = ("agent", "harness", "model", "effort", "fs", "sacrificial", "connectors_live", "root", "status_dir",
            "ao_script", "task_file", "spawn_file", "rebase", "layers_below")
    return dict({key: o[key] for key in keys}, schema_version=1, route_id=os.path.basename(o["run"]),
                run_dir=o["run"], route=f"{harness}:{o['model']}", session_id=c["session"] or o.get("resume"),
                argv=argv, prompt_bytes=c["prompt_bytes"], containment=containment, resume_of=o.get("resume_of"),
                stdin="stream-json" if harness == "agy" and c["prompt_bytes"] > AGY_ARGV_MAX else spec["stdin"],
                wrapper_pid=None, started_at=None)

def begin(o: dict, prompt: str, dry_run: bool, copy_from=None, files=()) -> int:
    """Make the launch folder, write files ((path, text, mode) each), prompt.md and launch.json, and start the wrapper
    in its own session."""
    record = prepare(o, prompt)
    run = record["run_dir"]
    if dry_run:
        emit(dict(record, dry_run=True))
        return 0
    os.makedirs(os.path.dirname(run), mode=0o700, exist_ok=True)
    try:
        os.mkdir(run, 0o700)
    except FileExistsError:
        raise Refusal(f"{run} appeared meanwhile; launch again") from None
    os.chmod(run, 0o700)
    if copy_from:
        skip = os.path.realpath(os.path.dirname(run))  # never copy the launch folders into themselves
        shutil.copytree(copy_from, o["root"], symlinks=True,
                        ignore=lambda d, names: [n for n in names if os.path.realpath(os.path.join(d, n)) == skip])
    for path, text, mode in files:  # a sacrificial run's task and spawn files, or an answer appended to that spawn file
        with open(path, mode, encoding="utf-8") as fh:
            fh.write(text)
    with open(os.path.join(run, "prompt.md"), "w", encoding="utf-8") as fh:
        fh.write(prompt)
    write_json(os.path.join(run, "launch.json"), record)
    wrapper = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_wrap", run], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    record.update(wrapper_pid=wrapper.pid, started_at=now())
    write_json(os.path.join(run, "launch.json"), record)
    emit({key: record[key] for key in ("route_id", "run_dir", "route", "wrapper_pid", "containment", "resume_of")})
    return 0

def cmd_wrap(a) -> int:
    """The detached wrapper: run the CLI in the minimal environment, then write exit.json."""
    run = a.route
    launch, prompt = read_json(os.path.join(run, "launch.json")), read_text(os.path.join(run, "prompt.md"))
    argv = [("--print=" + prompt) if token == PROMPT_ARG else token for token in launch["argv"]]
    data = {"prompt": prompt.encode("utf-8"), "stream-json": (json.dumps(
        {"event": "user", "message": {"role": "user", "content": prompt}}, ensure_ascii=False) + "\n").encode("utf-8")
    }.get(launch.get("stdin"))
    env = {name: os.environ[name] for name in ENV_NAMES if name in os.environ}
    cancelled = []
    signal.signal(signal.SIGTERM, lambda *_: cancelled.append(True))  # the CLI gets the same signal and ends
    code, error = None, None
    with open(os.path.join(run, "stdout.log"), "wb") as out, open(os.path.join(run, "stderr.log"), "wb") as err:
        try:
            child = subprocess.Popen(argv, cwd=launch["root"], env=env, stdout=out, stderr=err,
                                     stdin=subprocess.DEVNULL if data is None else subprocess.PIPE)
            if data is not None:
                try:
                    child.stdin.write(data)
                    child.stdin.close()
                except BrokenPipeError:
                    pass
            code = child.wait()
        except OSError as exc:
            error = f"cannot start {argv[0]}: {exc.strerror or exc}"
            err.write(f"xrun.py: {error}\n".encode("utf-8"))
    write_json(os.path.join(run, "exit.json"), dict(exit_code=code, error=error, cancelled=bool(cancelled), ended_at=now()))
    return 0

# ------------------------------------------------- verbs
def cmd_launch(a) -> int:
    task_file = os.path.abspath(a.task_file)
    task = read_json(task_file)
    if not isinstance(task, dict) or task.get("kind") != "task":
        raise Refusal(f"{task_file}: not a task file; pass the task JSON written for this agent")
    harness = a.harness or task.get("harness")
    if not harness or (a.harness and task.get("harness") and a.harness != task["harness"]):
        raise Refusal(f"--harness {a.harness} and the task's harness {task.get('harness')} must name one harness")
    agent, status_file, spawn = task.get("agent"), task.get("status_file"), task.get("spawn_file")
    if not isinstance(agent, str) or not NAME_RE.match(agent) or not isinstance(status_file, str):
        raise Refusal(f"{task_file}: the task needs an agent name of letters, digits, '.', '_' or '-', and a status_file")
    if not isinstance(spawn, str) or not os.path.isfile(spawn):
        raise Refusal(f"{task_file}: no spawn_file to send; run ao.py package TASK_FILE --out SPAWN_FILE first")
    workdir = task.get("workdir")
    if a.sacrificial and not (isinstance(workdir, str) and os.path.isabs(workdir) and os.path.isdir(workdir)):
        raise Refusal(f"{task_file}: --sacrificial copies the task's workdir and moves its paths, so the workdir "
                      f"must be an absolute folder that exists, not {workdir!r}")
    root = os.path.abspath(workdir or os.getcwd())
    if not os.path.isdir(root):
        raise Refusal(f"{task_file}: the workdir {root} is not a folder")
    model, effort = a.model, a.effort
    if harness == "agy" and effort:  # agy takes the listed slug alone: the effort is its suffix
        base, _, tail = model.rpartition("-")
        if base and tail in EFFORT_SUFFIXES and tail != effort:
            raise Refusal(f"agy: --model {model} carries effort {tail}, not --effort {effort}; pass the listed slug alone")
        model, effort = (model if base and tail in EFFORT_SUFFIXES else f"{model}-{effort}"), None
    status_dir = os.path.dirname(os.path.abspath(status_file))
    parents = {os.path.dirname(os.path.dirname(task_file)), os.path.dirname(status_dir)}
    folder = parents.pop() if len(parents) == 1 else os.path.commonpath([os.path.dirname(task_file), status_dir])
    for name, path in (("workdir", root), ("run folder", folder)):
        if any(ch in path for ch in UNSAFE):
            raise Refusal(f"the {name} {json.dumps(path)} holds a quote, backtick, $, \\ or newline, which "
                          "breaks a command that names it: move it to a path without them")
    run = next_run_dir(folder, agent)
    work = os.path.join(run, "root") if a.sacrificial else root
    program = HARNESSES[harness]["program"] if harness in HARNESSES else harness
    message, copied, block, copy = read_text(spawn).rstrip("\n"), None, None, ""
    if a.sacrificial:  # the agent follows the task's paths and, after compaction, its spawn_file: all lead into the copy
        start, end = message.rfind(TASK_OPEN), message.rfind(TASK_CLOSE)
        if start < 0 or end < start or loads(message[start + len(TASK_OPEN):end]) != task:
            raise Refusal(f"{spawn}: its <task> block is not the task in {task_file}; run ao.py package again")
        copied, access = {"workdir": root}, task.get("access")  # the standing text, packets and free text stay
        task_file, spawn = os.path.join(run, "task.json"), os.path.join(run, "spawn.md")
        task = dict(move_fields(task, ("workdir", "scope", "ground", "packets", "ao_script"), root, work),
                    task_file=task_file, spawn_file=spawn)
        if isinstance(access, dict):
            task["access"] = move_fields(access, ("read",), root, work)
        block = json.dumps(task, indent=2, ensure_ascii=False)
        message = message[:start + len(TASK_OPEN)] + block + message[end:]
        copy = COPY_LINE.format(original=root, root=work)
    preamble = PREAMBLE_WRITER if task.get("scope") else PREAMBLE_READER  # empty: read-only, whatever --fs says
    prompt = message + "\n\n" + preamble.format(program=program, root=work, copy=copy)
    o = dict(harness=harness, model=model, effort=effort, fs=a.fs, sacrificial=a.sacrificial, run=run, root=work,
             connectors_live=a.connectors_live, agent=agent, task_file=task_file, spawn_file=spawn, rebase=copied,
             status_dir=status_dir, ao_script=task.get("ao_script"), layers_below=int(task.get("layers_below") or 0))
    files = [(task_file, block + "\n", "w"), (spawn, prompt, "w")] if copied else []  # argv and record use this task too
    return begin(o, prompt, a.dry_run, copy_from=root if a.sacrificial else None, files=files)

def cmd_resume(a) -> int:
    parked_run = resolve(a.route, a.run_folder)
    parked = read_json(os.path.join(parked_run, "launch.json"))
    if run_state(parked_run, parked) == "running":
        raise Refusal(f"{parked['route_id']} is still running; wait for it before resuming")
    text = read_text(a.answer_file)
    blocks = JSON_FENCE_RE.findall(text)
    answer = json_object(blocks[-1] if blocks and not text.lstrip().startswith("{") else text)
    errors, _ = check_message(answer, parked.get("ao_script"), lambda v: [] if v.get("kind") == "answer" and isinstance(
        v.get("decision"), str) else ["/: an answer object with a decision"])
    if errors:
        raise Refusal(f"{a.answer_file}: not a valid answer: {'; '.join(errors)}")
    out = read_text(os.path.join(parked_run, "stdout.log"))
    session = HARNESSES[parked["harness"]]["parse"](out, parked_run)["session_id"] or parked.get("session_id")
    if not session:
        raise Refusal(f"{parked['route_id']}: no provider session id to resume")
    copied = parked.get("rebase")  # a sacrificial run's answers lead into its copy, as its task's path fields do
    answer = move_fields(answer, ("scope_add",), copied["workdir"], parked["root"]) if copied else answer
    ask = answer.get("ask_id")
    message = (f"Answer to {ask}: " if ask else "Answer: ") + answer["decision"] + "\n\n```json\n" + json.dumps(
        answer, indent=2, ensure_ascii=False) + "\n```\n"
    keys = ("harness", "model", "effort", "fs", "sacrificial", "connectors_live", "root", "agent", "task_file",
            "spawn_file", "rebase", "status_dir", "ao_script", "layers_below")
    o = dict({key: parked.get(key) for key in keys}, resume=session, resume_of=parked["route_id"],
             run=next_run_dir(os.path.dirname(os.path.dirname(parked_run)), parked["agent"]))
    files = [(parked["spawn_file"], "\n" + message, "a")] if copied else []  # the orchestrator appends to its own copy
    return begin(o, message, a.dry_run, files=files)  # a sacrificial run resumes in the same copy

def cmd_wait(a) -> int:
    pending = [resolve(ref, a.run_folder) for ref in a.routes]
    deadline = time.monotonic() + a.timeout if a.timeout else None
    while pending:
        for run in list(pending):
            launch = read_json(os.path.join(run, "launch.json")) or {}
            state = run_state(run, launch)
            if state != "running":
                print(json.dumps({"route_id": launch.get("route_id"), "run_dir": run, "state": state}), flush=True)
                pending.remove(run)
                if a.any:
                    return 0
        if pending and deadline is not None and time.monotonic() >= deadline:
            emit({"timeout": True, "pending": [os.path.basename(run) for run in pending]})
            return 1
        time.sleep(POLL_S if pending else 0)
    return 0

# A resumed codex thread reports its running total, so its usage is the delta from the launch it resumed. A resumed
# agy run may do the same, which is unproven, so its usage is reported as it comes with that caveat.
CUMULATIVE, MAYBE_CUMULATIVE = ("codex",), ("agy",)

def usage_delta(now, before):
    """now minus before, field by field; a field only now has stays whole."""
    if isinstance(now, dict):
        return {k: usage_delta(v, before.get(k) if isinstance(before, dict) else None) for k, v in now.items()}
    numbers = isinstance(now, (int, float)) and isinstance(before, (int, float)) and not isinstance(now, bool)
    return now - before if numbers else now

def resumed_usage(launch: dict, run: str, usage):
    """(usage of this launch alone, the harness's figure when it differs, how the usage was read)."""
    prior, harness = launch.get("resume_of"), launch["harness"]
    if not prior:
        return usage, None, "as reported"
    if harness in CUMULATIVE and isinstance(usage, dict):
        before_run = os.path.join(os.path.dirname(run), prior)
        before = HARNESSES[harness]["parse"](read_text(os.path.join(before_run, "stdout.log")), before_run)["usage"]
        if isinstance(before, dict):
            return usage_delta(usage, before), usage, f"delta from {prior}: the thread's total minus that launch's"
        return usage, None, f"as reported, a thread total that includes {prior}: its usage was not readable"
    if harness in MAYBE_CUMULATIVE:
        return usage, None, f"as reported; may include {prior}'s turns (unverified)"
    return usage, None, "as reported"

def cmd_result(a) -> int:
    run = resolve(a.route, a.run_folder)
    launch = read_json(os.path.join(run, "launch.json"))
    ended = read_json(os.path.join(run, "exit.json")) or {}
    state = run_state(run, launch)
    parsed = HARNESSES[launch["harness"]]["parse"](read_text(os.path.join(run, "stdout.log")), run)
    usage, reported, basis = resumed_usage(launch, run, parsed["usage"])
    found = extract_return(parsed["final_text"])
    errors, checked_by = check_message(found, launch.get("ao_script"), local_return_errors) if found else ([], None)
    listed = found.get("files") if found else None  # an invalid return's files can be any JSON value
    files = [{"path": path, "exists": os.path.exists(path), "size": os.path.getsize(path) if os.path.isfile(path) else None}
             for path in (listed if isinstance(listed, list) else []) if isinstance(path, str)]
    valid, error = found is not None and not errors, parsed["error"] or ended.get("error")
    failure = "lost" if state == "lost" and not valid else None
    if state == "exited" and not valid:
        failure = classify(ended.get("exit_code"), error, parsed["final_text"], read_text(os.path.join(run, "stderr.log")))
    emit({"route_id": launch["route_id"], "run_dir": run, "route": launch["route"], "state": state,
          "exit_code": ended.get("exit_code"), "provider_session_id": parsed["session_id"] or launch.get("session_id"),
          "return": found, "return_check": "absent" if found is None else ("ok" if valid else "invalid"),
          "return_errors": errors, "return_checked_by": checked_by, "files": files,
          "files_ok": all(f["exists"] and (f["size"] or 0) > 0 for f in files), "failure": failure, "error": error,
          "usage": usage, "usage_reported": reported, "usage_basis": basis, "cost_usd": parsed["cost_usd"],
          "model_proof": parsed["model_proof"],
          "containment": launch.get("containment"), "resume_of": launch.get("resume_of")})
    return 0

def cmd_cancel(a) -> int:
    """Kill the recorded process group until it is gone, whatever exit.json says: a descendant can outlive the CLI."""
    run = resolve(a.route, a.run_folder)
    launch = read_json(os.path.join(run, "launch.json"))
    exit_file, pid = os.path.join(run, "exit.json"), launch.get("wrapper_pid")
    deadline = time.monotonic() + 1
    while os.path.exists(exit_file) and pid_alive(pid) and time.monotonic() < deadline:  # exit.json is its last write
        time.sleep(POLL_S)
    if not own_group(pid, os.path.exists(exit_file)):
        emit({"route_id": launch["route_id"], "cancelled": False, "state": run_state(run, launch)})
        return 1
    for sig, grace in ((signal.SIGTERM, a.grace), (signal.SIGKILL, KILL_WAIT_S)):
        try:
            os.killpg(pid, sig)
        except OSError:
            pass
        deadline = time.monotonic() + grace
        while group_alive(pid) and time.monotonic() < deadline:
            time.sleep(POLL_S)
        if not group_alive(pid):
            break
    if not os.path.exists(exit_file):
        write_json(exit_file, dict(exit_code=None, error="killed after the grace period", cancelled=True, ended_at=now()))
    gone = not group_alive(pid)
    emit({"route_id": launch["route_id"], "cancelled": gone, "state": run_state(run, launch)})
    return 0 if gone else 1

# ------------------------------------------------- models
def run_listing(argv: list):
    try:
        done = subprocess.run(argv, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None

def parse_codex_models(text: str) -> list:
    """codex debug models: visibility list only; each model's own efforts, ultra included."""
    return [{"id": m["slug"], "label": m.get("display_name") or m["slug"], "default_effort": m.get("default_reasoning_level"),
             "efforts": [lv["effort"] for lv in m.get("supported_reasoning_levels") or [] if isinstance(lv, dict) and lv.get("effort")]}
            for m in json_object(text).get("models") or [] if isinstance(m, dict) and m.get("slug") and m.get("visibility") == "list"]

def parse_agy_models(text: str) -> list:
    """agy --output-format json models: one row per base model, the slug suffixes as its efforts."""
    groups = {}
    for row in ((json_object(text).get("command") or {}).get("data") or {}).get("models") or []:
        slug = row.get("id") if isinstance(row, dict) else None
        base, _, tail = (slug or "").rpartition("-")
        if base and tail in EFFORT_SUFFIXES:
            label = re.sub(r"\s*\([^)]*\)\s*$", "", row.get("label") or base)
            group = groups.setdefault(base, {"id": base, "label": label, "efforts": [], "default_effort": None})
            group["efforts"] = sorted(set(group["efforts"]) | {tail}, key=EFFORT_SUFFIXES.index)
        elif slug:
            groups.setdefault(slug, {"id": slug, "label": row.get("label") or slug, "efforts": None, "default_effort": None})
    return list(groups.values())

def parse_grok_models(text: str, cache) -> list:
    """grok models for the ids, the cache's info.* (nothing else) for labels and efforts; hidden models left out."""
    ids = re.findall(r"(?m)^\s+[*-]\s+(\S+)", text.split("Available models:", 1)[1]) if "Available models:" in text else []
    known = (cache.get("models") if isinstance(cache, dict) else None) or {}
    out = []
    for model in ids:
        info = (known.get(model) or {}).get("info") or {}
        efforts = [e["id"] for e in info.get("reasoning_efforts") or [] if isinstance(e, dict) and e.get("id")] or None
        if not info.get("hidden"):  # a custom model with no cache entry gets free-text effort (None)
            out.append({"id": model, "label": info.get("name") or model, "efforts": efforts,
                        "default_effort": info.get("reasoning_effort") if efforts else None})
    return out

def list_models(harness: str) -> dict:
    entry = {"harness": harness, "source": None, "fetched_at": None, "models": None}
    argv = {"codex": ["codex", "debug", "models"], "agy": ["agy", "--output-format", "json", "models"],
            "grok": ["grok", "models"]}.get(harness)
    if harness != "claude" and argv is None:
        return dict(entry, reason="not a harness xrun.py lists")
    if shutil.which(harness) is None:
        return dict(entry, reason=f"not installed: {harness} is not on PATH")
    if harness == "claude":
        return dict(entry, reason="claude has no listing command: read the host's own spawn schema, or take a free-text name")
    text = run_listing(argv)
    if text is None and harness == "codex":  # the catalog built into the binary, the last fallback
        argv, text = argv + ["--bundled"], run_listing(argv + ["--bundled"])
    source = " ".join(argv) + (" (stale)" if "--bundled" in argv else "")
    if text is None:
        return dict(entry, source=source, reason=f"{source} failed")
    cache = None if harness == "agy" or "--bundled" in argv else read_json(  # read after the listing refreshed it
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json" if harness == "codex"
        else Path.home() / ".grok" / "models_cache.json")
    models = parse_grok_models(text, cache) if harness == "grok" else \
        (parse_codex_models if harness == "codex" else parse_agy_models)(text)
    return dict(entry, source=source + (" + ~/.grok/models_cache.json" if harness == "grok" else ""), models=models,
                fetched_at=cache.get("fetched_at") if isinstance(cache, dict) else None)

def cmd_models(a) -> int:
    names = [a.harness] if a.harness else [h for h in ("claude", "codex", "agy", "grok") if h in providers()]
    emit({"schema_version": 1, "harnesses": [list_models(name) for name in names]})
    return 0

# ------------------------------------------------- command line
POSIX_NOTE = "The process route needs macOS or Linux; on Windows, run xrun.py inside WSL."
SIGN_IN_NOTE = ("Each CLI must be on PATH and signed in with a login it stores itself: the process gets a short "
                "environment allowlist and no credential variable.")
PROCESS_VERBS = ("launch", "wait", "result", "resume", "cancel", "_wrap")

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xrun.py", description=f"{__doc__.splitlines()[0]} {POSIX_NOTE}",
                                     epilog=SIGN_IN_NOTE)
    verbs = parser.add_subparsers(dest="verb", metavar="VERB", required=True)
    launch = verbs.add_parser("launch", help="start one agent detached; print its route_id and run_dir", description=(
        f"--dry-run prints the launch record and starts nothing; an agy argv shows {PROMPT_ARG} for the prompt text."))
    launch.add_argument("--harness", choices=sorted(HARNESSES), help="default: the task's harness")
    launch.add_argument("--task-file", required=True, help="the task file; its spawn_file is the message sent")
    launch.add_argument("--model", required=True, help="a model the harness lists (agy: the listed slug)")
    launch.add_argument("--effort", help="an effort the listing gives that model; omit for the host default")
    launch.add_argument("--fs", choices=("read-only", "workspace-write"), default="read-only")
    launch.add_argument("--sacrificial", action="store_true", help="run writable in a copy of the task's workdir, "
                        "an absolute folder; the task's path fields under it, and its task and spawn files, lead into "
                        "the copy, and the agent maps the rest")
    launch.add_argument("--connectors-live", action="store_true", help="leave connectors on, as agy and grok require; "
                        "the plan must show it")
    launch.add_argument("--dry-run", action="store_true")
    launch.set_defaults(func=cmd_launch)
    wait = verbs.add_parser("wait", help="block until the runs end, printing each as it ends")
    wait.add_argument("routes", metavar="ROUTE", nargs="+", help="run_dirs, or route ids with --run-folder")
    wait.add_argument("--any", action="store_true", help="return when the first run ends")
    wait.add_argument("--timeout", type=float, help="seconds; exit 1 once they pass")
    wait.set_defaults(func=cmd_wait)
    result = verbs.add_parser("result", help="print a run's return, state, usage and failure class")
    resume = verbs.add_parser("resume", help="send an answer to a parked run, as a new route")
    resume.add_argument("--answer-file", required=True, help="an answer object, or a reply whose last json block is one")
    resume.add_argument("--dry-run", action="store_true")
    cancel = verbs.add_parser("cancel", help="stop a run by killing its process group until the group is gone")
    cancel.add_argument("--grace", type=float, default=5.0, help="seconds between SIGTERM and SIGKILL")
    wrap = verbs.add_parser("_wrap")  # the detached wrapper that launch and resume start
    for verb, func in ((result, cmd_result), (resume, cmd_resume), (cancel, cmd_cancel), (wrap, cmd_wrap)):
        verb.add_argument("route", metavar="ROUTE", help="the run_dir launch printed, or a route id with --run-folder")
        verb.set_defaults(func=func)
    for verb in (wait, result, resume, cancel):
        verb.add_argument("--run-folder", help="the ao run folder that holds xrun/")
    models = verbs.add_parser("models", help="list each harness's models and efforts, read live")
    models.add_argument("--harness", help="one harness; default: every provider of this skill")
    models.set_defaults(func=cmd_models)
    return parser

def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if os.name == "nt" and args.verb in PROCESS_VERBS:
            raise Refusal(f"{args.verb}: {POSIX_NOTE} On Windows itself, plan this agent as a native one")
        return args.func(args)
    except Refusal as exc:
        sys.stdout.flush()
        print(f"xrun.py: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
