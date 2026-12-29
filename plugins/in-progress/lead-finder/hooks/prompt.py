#!/usr/bin/env python3
"""UserPromptSubmit hook: reminds the main chat of a lead-finder run in progress.

When the user asks something during a run, the main chat answers and can lose
the loop. `leadbook.py next` keeps active.json (in ~/.claude/lead-finder, or
LEAD_FINDER_HOME) in step with the runs that have work out; this hook turns it
into a line of context per run. It never blocks a prompt: whatever goes wrong,
it exits 0 and prints nothing.
"""
import json
import os
from datetime import datetime, timezone

STALE_HOURS = 12
WAITING = {
    "check_in": "it paused for its check-in and waits for the user's go (`resume`) or stop (`halt`)",
    "pilot_done": "its pilot is done and it waits for the user's go on the leads so far",
    "need_slices": "every planned slice has launched and it waits for the next batch of slices",
    "blocked": "work is waiting but no slot can take it: change the slots with `scale`",
}


def home() -> str:
    return os.environ.get("LEAD_FINDER_HOME") or os.path.join(os.path.expanduser("~"), ".claude", "lead-finder")


def hours_since(stamp: str):
    try:
        then = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds() / 3600


def line_for(run: str, entry: dict) -> str:
    name = os.path.basename(run.rstrip("/")) or run
    status = entry.get("status", "")
    counts = f"{entry.get('working', 0)} agents working, {entry.get('queued', 0)} slices queued"
    if status in WAITING:
        return f"lead-finder: run {name} ({counts}): {WAITING[status]}. Bring it up with the user after answering."
    if entry.get("manager") == "agent":
        return (f"lead-finder: run {name} is in progress ({counts}). Its lead-manager agent launches the agents: "
                "answer the user and launch none yourself; when the manager reports back, act on what it says and "
                "run `manager` again if the run goes on.")
    return (f"lead-finder: run {name} is in progress ({counts}). Answer the user briefly, then run `next` for it once "
            "and launch what it lists, and keep refilling on each completion notice. Hand long work (a dashboard, "
            "a deep analysis) to a background agent or leave it for after the run.")


def main() -> None:
    try:
        with open(os.path.join(home(), "active.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return
    runs = data.get("runs") if isinstance(data, dict) else None
    if not isinstance(runs, dict):
        return
    lines = []
    for run, entry in sorted(runs.items()):
        age = hours_since((entry or {}).get("updated")) if isinstance(entry, dict) else None
        if age is not None and age <= STALE_HOURS:
            lines.append(line_for(run, entry))
    if lines:
        print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - a reminder must never block the user's prompt
        pass
