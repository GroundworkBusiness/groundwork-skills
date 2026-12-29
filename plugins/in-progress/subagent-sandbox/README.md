# Subagent Sandbox

A Claude Code mod that runs an agent's shell commands offline, with your home folder hidden. Start the agent's description with `sandbox:` and the mod does the rest. It is in progress: it works, and it may still change.

## Read this first

- **Only Bash and Monitor commands are sandboxed.** The agent's Read, Write, Edit, WebFetch, WebSearch and connector tools are not. A sandboxed agent can still read a key with Read, or send data out with WebFetch, unless you [limit its tools](#limit-the-agents-other-tools) too.
- **If the mod is not loaded, nothing is sandboxed and nothing warns you.** [Check it](#check-that-it-works) before you rely on it.
- **What the agent writes is not safe to run just because it was written in here.** [Review it](#review-the-work) first.
- **No security professional has reviewed it.** Its own tests pass, and an AI agent that did not write it read the code in several rounds; what that found is fixed or listed under [Limits](#limits). Nobody has set out to break it. Do not make it your only protection for anything that matters.
- **Linux only.** macOS and Windows are not supported. There, a sandboxed agent's commands are refused.

## What it does

An agent is sandboxed when its launch description starts with `sandbox:`, such as `sandbox: review the export change`. Capitals and leading spaces do not matter. Any agent it starts is sandboxed too. Other agents and the main chat run as usual.

The mod has to know where an agent came from. If it does not, the agent's commands are refused, even if it was never meant for the sandbox, and the message says so. Start a new agent instead. This can happen to:

- a workflow agent that started before the mod was loaded, or that Claude Code restarted because it stalled;
- an agent outside the sandbox that another agent started, after you resume the session;
- a helper that Claude Code starts by itself.

Each command runs through [bubblewrap](https://github.com/containers/bubblewrap):

| Part | Inside the sandbox |
| --- | --- |
| Network | None. Only a private loopback, so a test server and its client work within one command. On a virtual machine, [one channel stays open](#limits). |
| Home folders | Hidden, except the Python versions that uv installed, read-only. |
| System folders (`/usr`, `/etc`, `/opt` and the like) | Read-only. In the top four levels of `/etc` and `/opt`, files that are closed to other users read as empty, and sockets do not answer. |
| Other folders, such as `/run`, `/var`, `/mnt` and `/srv` | Do not exist. That hides the Docker and SSH agent sockets. |
| The agent's worktree | Can be changed, except `.git` and `.claude`. |
| The main checkout | Read-only. A folder that is closed to you shows as empty. |
| Files that hold keys, in the main checkout and the worktrees inside it | Read as empty, by name: `.env`, `.env.*`, `*.env`, `.envrc`, `.dev.vars`, `local.settings.json`, `.npmrc`, `.netrc`, `.pypirc`, `.git-credentials`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa`, `id_ed25519`. `.env.example`, a `*.pem` that holds nothing but public certificates and `#` comments, and files already committed as they are stay readable. A link to a file in a hidden folder leads nowhere. In the main checkout, `.git` and any folder named `node_modules` or `.venv` are not searched. |
| Git | The agent can commit and make branches. The hooks in `.git/hooks`, settings, tags, remotes and packed history are read-only. Git's logs (the reflog) start empty in each command and are not kept. |
| Tokens in Git settings | Left out: user names and passwords in web addresses, everything under `credential`, and each setting whose name contains `pass`, `pwd`, `token`, `secret`, `auth`, `header`, `helper`, `cookie`, `credential` or `key`. This covers the repository's settings and those of its submodules. |
| Environment | Only `PATH`, `HOME`, `LANG`, your Git name and email, and what Bash sets itself. |
| `/tmp` | New and empty for each command. |

A command is refused, never run outside, when:

- bubblewrap is missing, or the check itself fails;
- the agent is in the main checkout;
- a folder in the agent's worktree cannot be searched for key files. The message names it;
- a Git filter is set anywhere but in the repository's own settings file: in your global or system-wide Git settings, in the settings of a single worktree, or in a file that any of these settings include. Claude Code runs `git status` in the worktree when the agent finishes, and such a filter could then run the agent's files outside the sandbox. Git LFS is fine with its standard command, the one `git lfs install` writes.

If files disappear from the worktree just as a command starts, as during a build in the background, the search for key files can fail and the command is refused. Nothing is wrong: try again, or wait for the build.

A sandboxed agent also cannot open a web socket with Monitor, use PowerShell, run commands on another attached machine, or run the commands some skills hold.

An agent for the sandbox has to run inside the Claude Code session that starts it. As a separate Claude Code, it would look like a main chat there, and its commands would run outside the sandbox. So these launches are refused, and the message says what to do instead:

- as a teammate, which is what an agent with a name becomes when agent teams are on. Leave the name out;
- in the cloud, with `isolation: remote`. Use `isolation: worktree`. The mod sees this only in the launch itself ([what it does not see](#limits)).

## Requirements

- Linux with bubblewrap, Git and Bash in the system folders. On Debian or Ubuntu: `sudo apt-get install -y bubblewrap`.
- Claude Code with mods (hooks modules) turned on. Tested with version 2.1.358.
- A linked Git worktree for the agent. Ask for the agent to run in its own worktree, or set `isolation: worktree` in its agent file. A worktree inside another worktree or inside a submodule is refused.

If every command fails with a message about a uid map or a namespace, your system blocks what bubblewrap needs. Some Ubuntu versions do this by default.

## Try it

1. Clone the repository:

   ```bash
   git clone https://github.com/GroundworkBusiness/groundwork-skills.git
   ```

2. In your own project, start Claude Code with the mod. It loads for that session only.

   ```bash
   claude --plugin-dir /absolute/path/to/groundwork-skills/plugins/in-progress/subagent-sandbox
   ```

3. Ask for an agent:

   > Launch an agent in its own worktree with the description "sandbox: review the export change". Have it review the last commit.

Claude Code asks before each command as usual, and what it shows is the wrapped command. To allow them all, add this rule to your settings, with your own path:

```text
Bash(/bin/bash '/absolute/path/to/groundwork-skills/plugins/in-progress/subagent-sandbox/hooks/sandbox.sh':*)
```

Your other permission rules and hooks see the wrapped command too. A rule written for `git status` or `rm` does not match it.

## Check that it works

Ask for an agent with the description `sandbox: check the box`, in its own worktree, and have it run:

```bash
curl -sS -m 5 https://example.com; ls -d /root/.claude /home/*/.claude
```

curl should answer `Could not resolve host`, and `ls` should answer `No such file or directory` twice. If curl prints a page, or `ls` names a folder, the mod is not on. Stop the agent.

With [Subagent View](../subagent-view/) on as well, a sandboxed agent shows 🚫 in the band above the prompt.

## Review the work

Do this from the main checkout, when no sandboxed agent is running, and before you open, run or merge anything. It needs Git 2.30 or later. Put the agent's branch in place of `<branch>`:

```bash
find .git/objects .git/refs .git/worktrees -type l
git fsck --no-dangling
git diff --merge-base refs/remotes/origin/main <branch>
```

- `find` should print nothing. A link there can make Git write somewhere else.
- `git fsck` should report no error. The agent can replace a recent commit or file under the same ID, and this finds it.
- `git diff` then shows every change on the branch. Write `refs/remotes/origin/main` in full, since the agent can move your `main` and can make a branch named `origin/main`. If it stops at "multiple merge bases", do not merge the branch.

Check `main`, or any other local branch you go on to use, the same way. With no remote, run `git tag before-agent` before you start the agent and compare with `refs/tags/before-agent`. The agent cannot change tags.

This covers the branch, not the worktree, which can hold files that Git does not show. Do not open the worktree. When you are done, remove it from the main checkout:

```bash
git worktree remove --force <folder>
```

## Limit the agent's other tools

Give the agent a file of its own that lists its tools. This one, in `.claude/agents/offline-reviewer.md`, has a shell and nothing else, so everything it reads goes through the sandbox:

```markdown
---
name: offline-reviewer
description: Reviews a change offline.
tools: Bash
isolation: worktree
---
Review the change you are given. You have only a shell, and it is offline.
```

Then ask for the `offline-reviewer` agent with a description that starts with `sandbox:`. The file alone does not sandbox it.

## Limits

- **Treat the worktree as untrusted,** even after you have [reviewed the branch](#review-the-work). Tests, scripts and Git settings the agent wrote run without the sandbox when you or your editor run them. So do Git hooks, if `core.hooksPath` names a folder in the worktree, and any file there that your Git settings include. Even `git status` in the worktree can start a program the agent planted.
- **Claude Code runs Git in the worktree by itself when the agent finishes.** In version 2.1.358 it does so with hooks, nested repositories and the repository's own filters turned off, and the planted programs we tried did not start. Another version may differ.
- **An agent sent to the cloud by its own file, or by a workflow, is not sandboxed.** The mod cannot see that before the agent starts. If an agent file says `isolation: remote`, the chat is told right after the start to stop the agent. For a workflow there is no warning. Nor is there for a Claude Code session you start yourself, such as with `claude -p`: it is a main chat.
- **It can harm the repository's history.** It can move any local branch, and delete or replace recent commits that Git has not packed yet. Git keeps no log of it. Push or copy work you care about first.
- **It can read the rest of the repository:** all history, other files in the main checkout, and other worktrees inside it. A key in a file with another name is not hidden, nor is one in a system file that every user can read, such as `/etc/environment`. Nor is a token written in some other way, such as inside a command in the Git settings, in a file they include, or in the settings of a separate repository kept in the checkout.
- **Keep key files out of the agent's worktree.** They read as empty, but an agent that moves or closes folders from a background command, just as another command starts, can read one in a subfolder.
- **Key files are found when a command starts.** If one is made or replaced from outside while a command runs, that command can read it. The same goes for the Git settings: any `git config` you run outside replaces them, tokens included. So do not edit either while a sandboxed agent works.
- **It is not a virtual machine.** The agent shares your kernel, with no filter on system calls and no limit on processor, memory or disk use. If your computer is itself a virtual machine, the agent can reach services its host offers over a VM socket (vsock).
- **Sockets elsewhere in the system folders** are not hidden, such as one in `/usr` or deeper than four levels in `/opt`.
- **Some commands do not work inside:** `git push`, `fetch`, `stash`, `tag` and deleting a branch. `rebase`, `merge` and `cherry-pick` can leave errors behind. So do them outside. Tools installed in your home folder are not found. To show one more folder, read-only, add it to the list in `hooks/sandbox.sh`.
- **The agent cannot change `.claude` from the shell,** because Claude Code runs commands named there.
- **The agent cannot change a key file that reads as empty.** One it makes itself reads as empty from its next command on.

## Run the tests

From the top folder of the clone:

```bash
claude plugin validate plugins/in-progress/subagent-sandbox
claude plugin test plugins/in-progress/subagent-sandbox
bash plugins/in-progress/subagent-sandbox/tests/sandbox-script.sh
```

The second checks which commands are sent to the sandbox. The third runs the sandbox for real in throwaway repositories, on Linux with bubblewrap, and also needs Python. Root can open every folder, so if you are root, run the third as an ordinary user too:

```bash
unshare --user --map-user=1000 --map-group=1000 bash plugins/in-progress/subagent-sandbox/tests/sandbox-script.sh
```
