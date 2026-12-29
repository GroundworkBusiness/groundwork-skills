#!/usr/bin/env python3
"""PostToolUse and PostToolUseFailure hook: records what a lead-finder agent's page read really returned.

Agents log each read's outcome themselves with `tick`, and a quick agent can log
a refused page as "ok", so it never reaches a browser agent. This hook sees the
tool's own answer (its HTTP code and size, or the error), and for a read that
did not come back whole it runs `leadbook.py observe`; `tick` then counts the
read as what it was. Reads that worked, the main chat and other agents pass
straight through, and whatever goes wrong, it exits 0.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lead_hooks import launch_of, read_input, subagent_transcript  # noqa: E402

EMPTY_BYTES = 50  # a page with less than this came back empty


def outcome_of(data: dict):
    """(outcome, note) in leadbook's words, or None for a read that worked or an answer this cannot read."""
    if data.get("hook_event_name") == "PostToolUseFailure":
        return "failed", " ".join(str(data.get("error") or "the read failed").split())[:120]
    answer = data.get("tool_response")
    if not isinstance(answer, dict):
        return None
    try:
        code = int(answer.get("code"))
    except (TypeError, ValueError):
        return None
    note = f"HTTP {code} {answer.get('codeText') or ''}".strip()
    if code == 429:
        return "limited", note
    if code in (401, 403, 407, 451):
        return "blocked", note
    if code >= 400:
        return "failed", note
    try:
        size = int(answer.get("bytes"))
    except (TypeError, ValueError):
        return None
    return ("empty", f"{note}, {size} bytes") if size < EMPTY_BYTES else None


def main() -> None:
    data = read_input()
    if data.get("tool_name") != "WebFetch" or not (data.get("agent_id") or data.get("agent_type")):
        return
    seen = outcome_of(data)
    url = str((data.get("tool_input") or {}).get("url") or "")
    if not seen or not url:
        return
    launch = launch_of(subagent_transcript(data))
    if not launch:
        return
    leadbook, run, agent = launch
    subprocess.run([sys.executable, leadbook, "observe", run, "--agent", agent, "--url", url,
                    "--outcome", seen[0], "--note", seen[1]], capture_output=True, timeout=8)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - the agent's own tick still logs the read
        pass
    sys.exit(0)
