#!/bin/bash
# usage: sandbox.sh '<command>'
# Runs one command from a linked git worktree, offline. It sees the system folders and the
# repository, read-only, with files that hold keys covered. It can change the worktree and the
# git files a commit writes. The README says what this does not protect.
set -euo pipefail
refuse() { echo "sandbox: $1" >&2; exit 97; }
[[ $# -eq 1 ]] || refuse "takes exactly one command"

# This script's own tools come from the system folders only. PATH may hold a folder of the
# worktree (a venv, node_modules/.bin), where an agent could plant a program named git.
command_path=$PATH
for PATH in "$command_path" /usr/local/bin:/usr/bin:/bin; do
  command -v bwrap >/dev/null || refuse "bubblewrap (bwrap) is not installed, so nothing runs"
done

here=$(pwd -P)
worktree=$(git rev-parse --show-toplevel 2>/dev/null) || refuse "$here is not inside a git worktree"
cd "$worktree"
own_git=$(realpath "$(git rev-parse --git-dir)")
git_dir=$(realpath "$(git rev-parse --git-common-dir)")
main=${git_dir%/.git} # a bare repository has no main checkout, so this is the repository itself
[[ $own_git == "$git_dir"/worktrees/* ]] || refuse "$worktree is the main checkout, not a linked worktree"

# A .git made in a subfolder of the worktree could name any folder as its repository.
above=$worktree
while above=${above%/*}; [[ -n $above ]]; do
  [[ ! -f $above/.git ]] || refuse "$worktree is inside another worktree, $above"
done
home=$(realpath -m "${HOME:-/root}")
for shown in "$main" "$worktree"; do
  [[ $home/ != "$shown"/* ]] || refuse "$shown holds the home folder, which must stay hidden"
done
empty=$(dirname "$(realpath "$0")")/empty # what a covered file reads as
[[ -f $empty && ! -s $empty ]] || refuse "$empty must be an empty file"
for trusted in "$git_dir" "${empty%/*}"; do
  [[ $trusted/ != "$worktree"/* ]] || refuse "$trusted is inside the worktree, where the agent could change it"
done

# Claude Code runs git status in the worktree when the agent finishes. It turns off the filters in
# the repository's settings, but not the global ones, and a filter can run a file of the worktree.
# Git calls a filter from a file those settings include local too, yet git config --local leaves it
# out, so it counts as one that stays on. So does one from the settings of a single worktree.
filters() { git config "$@" --show-scope --get-regexp '^filter\..*\.(clean|process)$' || [[ $? -eq 1 ]]; }
all_filters=$(filters) && own_filters=$(filters --no-includes) || refuse "git cannot list its settings"
while IFS= read -r line; do
  key=${line#*$'\t'} program=${key#* } key=${key%% *}
  [[ -n $line && ! $program =~ ^git-lfs\ (clean\ --\ %f|filter-process( --skip)?)$ ]] || continue
  [[ $line != local$'\t'* || $'\n'$own_filters$'\n' != *$'\n'"$line"$'\n'* ]] || continue
  refuse "$key is set outside this repository's own git settings file, so it could run the agent's files outside the sandbox. To see which file sets it: git config --show-origin --get-all $key. Move it to the settings of the repositories that need it (git config --local)"
done <<<"$all_filters"

# Anything not bound here does not exist inside: home folders, /run and /var with their sockets,
# other disks. Add a folder to this list to show it, read-only. bwrap leaves the kernel settings
# in /proc/sys open to root, and one of them names a program the kernel runs outside.
binds=(--dev /dev --proc /proc --ro-bind /proc/sys /proc/sys --tmpfs /tmp --tmpfs /var/tmp)
visible=(/usr /bin /sbin /lib /lib32 /lib64 /libx32 /etc /opt /nix/store /nix/var/nix/profiles)
for folder in "${visible[@]}"; do binds+=(--ro-bind-try "$folder" "$folder"); done
# The Python versions uv installs are the one part of the home folder shown: a venv links to them.
uv_python=${HOME:-/root}/.local/share/uv/python
binds+=(--tmpfs "$home" --ro-bind-try "$uv_python" "$uv_python")
binds+=(--ro-bind "$main" "$main" --bind "$worktree" "$worktree" --bind "$own_git" "$own_git")
in_home=("$uv_python" "$main" "$worktree") # shown even where the home folder around them is hidden

# A commit writes loose objects and its branch. Packed history, tags, remotes and replace refs
# stay read-only.
binds+=(--bind "$git_dir/objects" "$git_dir/objects" --bind "$git_dir/refs/heads" "$git_dir/refs/heads")
for folder in pack info; do
  binds+=(--ro-bind-try "$git_dir/objects/$folder" "$git_dir/objects/$folder")
done
# Git outside follows a link when it writes a log, so the agent gets empty logs of its own, thrown
# away after each command. gc.log is the one log git keeps beside them.
mkdir -p "$git_dir/logs"
binds+=(--tmpfs "$git_dir/logs" --tmpfs "$own_git/logs" --ro-bind "$empty" "$own_git/gc.log")

# Read-only in the worktree too, because programs outside the sandbox follow these files: .git and
# the three files below tell git which repository and settings to use, and .claude (hooks,
# agents, mods, skills, settings) tells Claude Code which commands to run. All of .claude, since
# a part could be added where it is missing, or swapped by moving the folder around it.
[[ -e $own_git/config.worktree ]] || : >"$own_git/config.worktree"
mkdir -p "$worktree/.claude"
for kept in "$worktree/.git" "$worktree/.claude" "$own_git/commondir" "$own_git/gitdir" "$own_git/config.worktree"; do
  [[ ! -L $kept ]] || refuse "$kept is a link, so it cannot be kept read-only"
  binds+=(--ro-bind "$kept" "$kept")
done
for log in "$own_git/logs" "$own_git/gc.log"; do
  [[ ! -L $log ]] || refuse "$log is a link, so git outside could write into another file. Delete it"
done

# Git settings can hold a token, in an address, a header or a helper. Git itself reads each file
# here, so it does not matter how the file is written.
settings() { # prints a settings file without the names that say secret, and without user names in addresses
  local entry key name section part
  git config --file "$1" --no-includes --list -z | while IFS= read -r -d '' entry; do
    key=${entry%%$'\n'*} name=${key##*.} section=${key%%.*}
    [[ $section != credential && ! $name =~ pass|pwd|token|secret|auth|header|helper|cookie|credential|key ]] || continue
    part=${key#"$section"} part=${part%"$name"} # . or .part.
    if [[ $part == . ]]; then printf '[%s]\n' "$section"
    else part=${part:1:-1} part=${part//\\/\\\\}; printf '[%s "%s"]\n' "$section" "${part//\"/\\\"}"; fi
    if [[ $entry == "$key" ]]; then printf '\t%s\n' "$name"; continue; fi
    entry=${entry#*$'\n'} entry=${entry//\\/\\\\} entry=${entry//\"/\\\"}
    printf '\t%s = "%s"\n' "$name" "${entry//$'\n'/\\n}"
  done | sed -E 's#://[^/[:space:]]*@#://#g'
}
# A search that succeeds prints "end" last, and every path it prints is absolute. Do not use wait
# for this: under load, bash can report that a search which succeeded had failed.
files=("$git_dir/config" "$git_dir/config.worktree" "$git_dir"/worktrees/*/config.worktree)
if [[ -d $git_dir/modules ]]; then # submodules. A branch can be named config too, but has no objects beside it.
  mapfile -d '' -O "${#files[@]}" -t files < <(find "$git_dir/modules" \( -name config -o -name config.worktree \) -execdir test -d objects \; -print0 && printf 'end\0')
  [[ ${files[-1]} == end ]] || refuse "the search of $git_dir/modules for settings failed"
  unset 'files[-1]'
fi
for file in "${files[@]}"; do
  [[ -s $file ]] || continue
  text=$(settings "$file") || refuse "git cannot read the settings in $file"
  exec {clean}<<<"$text"
  binds+=(--ro-bind-data "$clean" "$file")
done

# Files that hold keys, by name, read as empty. One whose content git already stores is left
# alone: the agent can read it in the history, and covering it would show as a change. Sockets
# are covered too, since a program outside may answer on one with no network at all. So are
# folders closed to you, whose key files cannot be found, and which an agent might open later.
key_files=()
for name in .env '.env.*' '*.env' .envrc .dev.vars local.settings.json .npmrc .netrc .pypirc \
  .git-credentials '*.pem' '*.key' '*.p12' '*.pfx' id_rsa id_ed25519; do
  key_files+=(-o -name "$name")
done
closed=(-type d ! \( -readable -executable \) -prune)
key_files=(\( "${closed[@]}" -o -type s -o ! -type d \( -false "${key_files[@]}" \) ! -name .env.example \))
is_visible() {
  local folder
  for folder in "${in_home[@]}"; do [[ $1/ != "$folder"/* ]] || return 0; done
  [[ $1/ != "$home"/* ]] || return 1
  for folder in "${visible[@]}"; do [[ $1/ != "$folder"/* ]] || return 0; done
  return 1
}
# Public certificates are not a key, and Python cannot start an https client without its list of them.
# Outside a certificate, only comments and empty lines pass. If awk cannot read the file, it is covered.
only_certificates() {
  awk '{ sub(/\r$/, "") }
    /^-----BEGIN CERTIFICATE-----$/ && !inside { inside = found = 1; next }
    /^-----END CERTIFICATE-----$/ && inside { inside = 0; next }
    inside ? !/^[A-Za-z0-9+\/=]*$/ : !/^(#.*)?$/ { other = 1; exit }
    END { exit !found || inside || other }' "$1" 2>/dev/null
}
cover() { # covers what find finds with these arguments
  local paths path blob
  mapfile -d '' -t paths < <(find "$@" -print0 && printf 'end\0')
  [[ ${#paths[@]} -gt 0 && ${paths[-1]} == end ]] || refuse "the search of $1 for files that hold keys failed. If something else was changing files there, try again"
  unset 'paths[-1]'
  for path in "${paths[@]}"; do
    if [[ -L $path ]]; then
      IFS= read -r -d '' path < <(realpath -z -- "$path") || continue
      is_visible "$path" || continue # a cover on a hidden file would tell the agent that it exists
    fi
    if [[ -d $path ]]; then
      [[ $path/ != "$worktree"/* || ( -r $path && -x $path ) ]] ||
        refuse "the folder $path is closed, so it cannot be searched for files that hold keys. Outside the sandbox, open it (chmod u+rwx) or delete it, then try again"
      binds+=(--tmpfs "$path"); continue
    fi
    [[ -f $path || -S $path || -p $path ]] || continue
    if [[ -f $path && $path == *.pem ]] && only_certificates "$path"; then continue; fi
    if [[ -f $path ]] && blob=$(git hash-object --no-filters -- "$path" 2>/dev/null) &&
      GIT_NO_LAZY_FETCH=1 git cat-file -e "$blob" 2>/dev/null; then continue; fi
    binds+=(--ro-bind "$empty" "$path")
  done
}
skipped=(-samefile "$worktree" -o -samefile "$git_dir" -o -name node_modules -o -name .venv)
# No folder of a worktree is skipped: its agent could move a key file into one with a skipped name.
for file in "$git_dir"/worktrees/*/gitdir; do
  tree=$(cd "${file%/*}" && realpath -e -- "$(<gitdir)" 2>/dev/null) || continue
  [[ $tree == "$main"/* && ${tree%/.git} != "$worktree" ]] || continue
  skipped+=(-o -samefile "${tree%/.git}")
  cover "${tree%/.git}" -ignore_readdir_race "${key_files[@]}"
done
cover "$main" -ignore_readdir_race \( "${skipped[@]}" \) -prune -o "${key_files[@]}"
cover "$worktree" "${key_files[@]}"
cover "$git_dir" -maxdepth 1 -type s
# An agent can write the settings of a submodule in its worktree, so nothing here may read them.
cover "$git_dir/worktrees" -ignore_readdir_race \( "${closed[@]}" -o -path '*/modules/*' \( -name config -o -name config.worktree \) \)
# Root can read the system files that are closed to other users.
for folder in /etc /opt; do
  [[ ! -d $folder ]] || cover "$folder" -maxdepth 4 \( -type d \( ! -perm -o=x -o ! -readable \) -prune -o -type f ! -perm -o=r -o -type s \)
done

# The home folders hide the global git settings, so a commit takes its identity from outside.
name=$(git config user.name || true)
email=$(git config user.email || true)
[[ -z $name ]] || binds+=(--setenv GIT_AUTHOR_NAME "$name" --setenv GIT_COMMITTER_NAME "$name")
[[ -z $email ]] || binds+=(--setenv GIT_AUTHOR_EMAIL "$email" --setenv GIT_COMMITTER_EMAIL "$email")

# Where bwrap can, no new namespaces inside: they open more of the kernel to the agent.
no_namespaces=(--unshare-user --disable-userns)
env -i PATH="$PATH" bwrap --ro-bind / / --proc /proc --unshare-pid "${no_namespaces[@]}" true 2>/dev/null || no_namespaces=()

# env -i, because bwrap's own environment can be read inside, at /proc/1/environ. --cap-drop,
# because root keeps the right to unmount all of the above without it.
exec env -i PATH="$PATH" bwrap "${binds[@]}" \
  "${no_namespaces[@]}" --unshare-net --unshare-pid --unshare-ipc --cap-drop ALL --new-session --die-with-parent \
  --setenv PATH "$command_path" --setenv HOME /tmp --setenv LANG C.UTF-8 \
  --chdir "$here" -- bash -c -- "$1"
