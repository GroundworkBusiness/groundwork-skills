#!/usr/bin/env python3
"""PreToolUse hook: keeps lead-finder agents to their brief.

For a lead-finder agent, Bash may run only this plugin's leadbook.py, one command per
call and only the subcommands its role uses, and WebFetch may not read a domain the run
blocks. The main chat and every other agent pass straight through. The agents
read pages anyone can write, so this holds even when a page tells an agent to do
something else, such as deleting the run or settling a conflict for the user.
"""
import json
import os
import re
import shlex
import sys
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lead_hooks import (LAUNCH, MANAGER_LAUNCH, is_shipped, launch_message, named_role, read_input,  # noqa: E402
                        shipped_leadbook, subagent_transcript)

# The leadbook.py subcommands each role runs: a search agent's are the ones the agent prompt gives it, the manager's the
# ones its agent file and `next --wave` give it. The rest change or delete what is the user's, so the main chat runs them.
SEARCH = ("add", "brief", "claim", "done", "location", "seen", "tick")
SUBCOMMANDS = {"lead-searcher": SEARCH, "lead-reader": SEARCH,
               "lead-manager": ("next", "requeue", "scale", "status", "tally", "usage")}
OPERATORS = set("();<>|&")
# How the briefs, the launch messages and `next` start a command: python3, then leadbook.py's path. The path is one word
# with nothing in it for the shell to expand, in quotes or out, so the file checked here is the file that runs.
START = re.compile(r"""[ \t]*python3[ \t]+(?:"((?:[^"$`\\]|\\[^"$`\\])*)"|'([^']*)'|([\w@%+=:,./-]+))[ \t]""")


def one_command() -> str:
    return ("lead-finder agents run only leadbook.py commands, one per call, written out in full as the brief gives "
            f'them: each starts with python3 "{shipped_leadbook()}", and has no ;, &&, |, >, backticks, $( ) or '
            "$' '. Run the command again on its own.")


def leadbook_subcommand(command: str) -> str:
    """What follows leadbook.py in a command that runs only that: its subcommand, or whatever stands in its place, an
    option included. '' for any other command, another file named leadbook.py included."""
    if any(part in command for part in ("\n", "`", "$(", "${", "$'")):  # shlex ends a $' ' where the shell does not
        return ""
    start = START.match(command)
    if not start or not is_shipped(next(filter(None, start.groups()), "")):
        return ""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""  # a # inside a word starts no comment in the shell, so what follows it would run
        tokens = list(lexer)
    except ValueError:
        return ""
    if any(token and set(token) <= OPERATORS for token in tokens):
        return ""
    return tokens[2] if len(tokens) > 2 else ""


def not_yours(subcommand: str, allowed: tuple) -> str:
    return (f"`{subcommand[:40]}` is not one of your leadbook.py commands. You run only {', '.join(allowed)}, the word "
            "right after leadbook.py; the main chat runs the rest, on the user's word. Go on with your brief, and if the "
            "run needs something else, say so in your final reply.")


def host_of(url: str) -> str:
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def blocked_by(run: str) -> list:
    try:
        with open(os.path.join(run, "plan.json"), encoding="utf-8") as handle:
            return [d.lower().strip() for d in json.load(handle).get("blocked_domains", []) if d.strip()]
    except (OSError, ValueError, AttributeError):
        return []


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    sys.exit(0)


def main() -> None:
    data = read_input()
    if not data.get("agent_id") and not data.get("agent_type"):
        return  # the main chat
    tool, args = data.get("tool_name"), data.get("tool_input") or {}
    command = str(args.get("command") or "") if tool == "Bash" else ""
    role, launch = named_role(data), None
    if not role or tool == "WebFetch":
        message = launch_message(subagent_transcript(data))
        launch = LAUNCH.search(message or "")
        if not role and launch:
            role = "lead-searcher"  # or a reader: they run the same commands
        elif not role and MANAGER_LAUNCH.search(message or ""):
            role = "lead-manager"
        elif not role and (message is not None or "leadbook.py" not in command):
            return  # another agent, or one no transcript places: only its leadbook.py commands are held, to SEARCH
    if tool == "Bash":
        subcommand, allowed = leadbook_subcommand(command), SUBCOMMANDS.get(role, SEARCH)
        if not subcommand:
            deny(one_command())
        if subcommand not in allowed:
            deny(not_yours(subcommand, allowed))
    if tool == "WebFetch" and launch:
        host = host_of(str(args.get("url") or ""))
        for domain in blocked_by(launch.group(2)):
            if host == domain or host.endswith("." + domain):
                deny(f"{host} is on this run's blocked list. Skip it and go on with your next page.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001 - an error here lets the call through, as no hook would
        pass
