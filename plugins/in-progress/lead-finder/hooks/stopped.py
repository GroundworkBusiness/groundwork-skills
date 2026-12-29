#!/usr/bin/env python3
"""SubagentStop hook: records a finished lead-finder agent's usage.

It reads the agent's own transcript for the numbers its completion notice
carries (the tokens of its last request, its tool uses and its time), plus the
tokens it spent by kind over all its requests (input, cache write, cache read,
output), each message counted once, and passes them to `leadbook.py usage --by
hook`, so the main chat need not. It never stops
an agent from stopping: whatever goes wrong, it exits 0 and the main chat
records the usage from the notice instead (`next` lists what is missing).
"""
import os
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lead_hooks import entries, launch_of, read_input, subagent_transcript  # noqa: E402

TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
KIND_FLAGS = ("--input", "--cache-write", "--cache-read", "--output")  # leadbook usage's flag for each of TOKEN_KEYS
NOT_COUNTED = ("SubagentHandback",)  # the agent's report back, not a tool use the notice counts


def stamp(value: str):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def usage_of(path: str):
    last, tools, first_at, last_at, spent = None, set(), None, None, {}
    for index, entry in enumerate(entries(path)):
        at = stamp(entry.get("timestamp"))
        if at:
            first_at, last_at = first_at or at, at
        if entry.get("type") != "assistant":
            continue
        message = entry.get("message") or {}
        if message.get("usage"):
            last = message["usage"]
            # a message can be written more than once as it streams: its last usage counts, once
            spent[message.get("id") or entry.get("requestId") or entry.get("uuid") or index] = last
        for block in message.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") not in NOT_COUNTED:
                tools.add(block.get("id"))
    tokens = sum(int(last.get(k) or 0) for k in TOKEN_KEYS) if last else 0
    duration = int((last_at - first_at).total_seconds() * 1000) if first_at and last_at else None
    kinds = [sum(int(u.get(k) or 0) for u in spent.values()) for k in TOKEN_KEYS]
    return tokens, len(tools), duration, kinds


def main() -> None:
    data = read_input()
    path = subagent_transcript(data)
    launch = launch_of(path)
    if not launch:
        return
    script, run, agent = launch
    tokens, tools, duration, kinds = usage_of(path)
    command = [sys.executable, script, "usage", run, "--agent", agent, "--tokens", str(tokens),
               "--tool-uses", str(tools), "--by", "hook"]
    for flag, value in zip(KIND_FLAGS, kinds):
        command += [flag, str(value)]
    if duration is not None:
        command += ["--duration-ms", str(duration)]
    subprocess.run(command, capture_output=True, timeout=20)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - a hook must never keep an agent from stopping
        pass
    sys.exit(0)
