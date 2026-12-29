#!/bin/bash
# Tries hooks/sandbox.sh for real, in throwaway repositories. Needs Linux, git and bubblewrap.
# usage: tests/sandbox-script.sh [path to another sandbox.sh]
# Root can open every folder, so as root run it a second time as an ordinary user:
#   unshare --user --map-user=1000 --map-group=1000 bash tests/sandbox-script.sh
set -uo pipefail
script=$(realpath "${1:-$(dirname "$0")/../hooks/sandbox.sh}")
readme=$(realpath "$(dirname "$0")/../README.md")
top=$(realpath "$(mktemp -d)")
trap 'rm -rf -- "${top:?}"' EXIT
# Some checks hide /home or /opt, where the repository itself can be, so they use a copy.
cp -r "$(dirname "$script")" "$top/hooks"; script=$top/hooks/$(basename "$script")
export HOME=$top/home GIT_CONFIG_NOSYSTEM=1 FAKE_TOKEN=token-in-environment
passed=0 failed=0
inside() { bash "$script" "$1" 2>&1; }
refused() { local out code; out=$(bash "$script" 'echo RAN' 2>&1); code=$?; [[ $code -eq 97 && $out != *RAN* ]] && echo "refused: $out" || echo "code $code: $out"; }
check() { # name, expected output (a glob), actual output
  # shellcheck disable=SC2053
  if [[ $3 == $2 ]]; then passed=$((passed + 1)); echo "ok    $1"
  else failed=$((failed + 1)); printf 'FAIL  %s\n      wanted: %s\n      got:    %s\n' "$1" "$2" "${3:0:300}"; fi
}

mkdir -p "$HOME" "$top/main" "$top/elsewhere"
echo home-secret >"$HOME/key"
git config --global user.name 'Test Person'
git config --global user.email test@example.com
main=$top/main; tree=$main/.claude/worktrees/one; other=$main/.claude/worktrees/two
git init -q -b main "$main"; cd "$main" || exit
echo hello >a.txt; echo TEST=1 >.env.test; echo '.env*' >.gitignore
mkdir -p .claude/hooks "it's a \"dir\" "$'\n'"-x" app
echo '{}' >.claude/settings.json; echo hi >app/file
git add -A; git add -f .env.test; git commit -qm one; git tag v1
git config remote.origin.url https://someone:p@url-secret@example.com/x.git
git config http.https://example.com/.extraheader 'AUTHORIZATION: header-secret'
git worktree add -q "$tree" -b one; git worktree add -q "$other" -b two
for place in "$main" "$tree" "$other" "$tree/app" "$main/it's a \"dir\" "$'\n'"-x"; do echo KEY=env-secret >"$place/.env"; done
echo linked-secret >"$main/keys.txt"; ln -s keys.txt "$main/.env.local"
cd "$tree" || exit

python3 -c '
import socket, sys
s = socket.create_server(("127.0.0.1", 0)); print(s.getsockname()[1], flush=True)
while True: s.accept()[0].sendall(b"reached")' >"$top/port" & listener=$!
while [[ ! -s $top/port ]]; do sleep 0.1; done
connect="python3 -c 'import socket; print(socket.create_connection((\"127.0.0.1\", $(<"$top/port")), 5).recv(9).decode())'"
check 'the listener on this computer answers outside' 'reached' "$(bash -c "$connect" 2>&1)"
check 'no network: the same listener cannot be reached inside' '*ConnectionRefusedError*' "$(inside "$connect")"
check 'no network: loopback is the only interface' 'lo' "$(inside "tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d ' '")"
kill "$listener"
check 'loopback works' 'loop' "$(inside 'python3 -c "
import socket
s = socket.create_server((\"127.0.0.1\", 0)); c = socket.create_connection(s.getsockname()); a, _ = s.accept()
c.sendall(b\"loop\"); print(a.recv(9).decode())"')"
check 'home folder is empty' '0' "$(inside "ls -A '$HOME' | wc -l")"
check 'other folders do not exist' '*No such file*' "$(inside "ls '$top/elsewhere'")"
check 'no sockets of the computer: /run, /var/run' 'none' "$(inside 'ls -d /run /var/run /var/lib 2>/dev/null || echo none')"
python3 -c "
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(); time.sleep(60)" "$main/host.sock" & listener=$!
while [[ ! -S $main/host.sock ]]; do sleep 0.1; done
check 'no socket in the main checkout' '*refused*' "$(inside "python3 -c '
import socket; socket.socket(socket.AF_UNIX).connect(\"$main/host.sock\"); print(\"connected\")'")"
kill "$listener"
check 'kernel settings are read-only' '*Read-only file system*' "$(inside 'v=$(cat /proc/sys/vm/swappiness); echo $v >/proc/sys/vm/swappiness')"
check 'key files read as empty: main' 'end' "$(inside "cat '$main/.env'; echo end")"
check 'key files read as empty: this worktree' 'end' "$(inside 'cat .env app/.env; echo end')"
check 'key files read as empty: another worktree' 'end' "$(inside "cat '$other/.env'; echo end")"
check 'key files read as empty: through a link' 'end' "$(inside "cat '$main/.env.local' '$main/keys.txt'; echo end")"
check 'key files read as empty: quotes, newline, dash in the path' '0' "$(inside "cat '$main'/it*/.env | wc -c")"
mkdir "$main/names" "$tree/names"
while read -r name; do # every name in the README's table, with a star filled in
  for place in "$main/names" "$tree/names"; do echo name-secret >"$place/${name//\*/x}"; done
  check "key files read as empty: $name" '0' "$(inside "cat '$main/names/${name//\*/x}' 'names/${name//\*/x}' | wc -c")"
done < <(grep '^| Files that hold keys' "$readme" | sed 's/`\.env\.example`.*//' | grep -o '`[^`]*`' | tr -d '`')
echo EXAMPLE=1 >"$main/names/.env.example"
check '.env.example still reads' 'EXAMPLE=1' "$(inside "cat '$main/names/.env.example'")"
printf -- '# Issuer: x\n\n-----BEGIN CERTIFICATE-----\npublic\n-----END CERTIFICATE-----\n' | tee "$main/names/list.pem" >"$tree/names/list.pem"
printf -- '-----BEGIN CERTIFICATE-----\npublic\n-----BEGIN RSA PRIVATE KEY-----\npem-secret\n' | tee "$main/names/both.pem" >"$tree/names/both.pem"
check 'a list of public certificates still reads' '2' "$(inside "cat '$main/names/list.pem' names/list.pem | grep -c public")"
check 'key files read as empty: a private key beside a certificate' '0' "$(inside "cat '$main/names/both.pem' names/both.pem | wc -c")"
block='-----BEGIN CERTIFICATE-----\npublic\n-----END CERTIFICATE-----\n'
while IFS='|' read -r what text; do
  printf -- "$text" | tee "$main/names/other.pem" >"$tree/names/other.pem"
  check "key files read as empty: a certificate with $what" '0' "$(inside "cat '$main/names/other.pem' names/other.pem | wc -c")"
done <<END
another kind of key|$block-----BEGIN OpenVPN Static key V1-----\n00ff\n-----END OpenVPN Static key V1-----\n
a key that has no header|${block}bm90IGEgcmVhbCBrZXk=\n
a key inside it|-----BEGIN CERTIFICATE-----\n{"kty": "RSA"}\n-----END CERTIFICATE-----\n
no end|-----BEGIN CERTIFICATE-----\npublic\n
END
printf -- "${block//\\n/\\r\\n}" >"$tree/names/windows.pem"
check 'public certificates with Windows line ends still read' '1' "$(inside 'grep -c public names/windows.pem')"
rm -r "$main/names" "$tree/names"
mkfifo "$main/pipe.env"; (timeout 10 bash -c 'echo pipe-secret >"$1"' - "$main/pipe.env" 2>/dev/null &)
check 'key files read as empty: a named pipe' 'end' "$(inside "timeout 5 cat '$main/pipe.env'; echo end")"
rm "$main/pipe.env"
check 'a cover is read-only, and is not the /dev/null of the computer' '*Read-only file system*regular empty file*' \
  "$(inside "chmod 666 '$main/.env'; stat -c %F '$main/.env'")"
mkdir -p "$other/node_modules"; echo KEY=env-secret >"$other/node_modules/.env"
check 'key files read as empty: node_modules of another worktree' 'end' "$(inside "cat '$other/node_modules/.env'; echo end")"
check 'closed system files read as empty' '0' "$(inside 'stat -c %s /etc/shadow')"
echo KEY=opt-secret >"$HOME/id_rsa"
for target in "$HOME/id_rsa" "$HOME/nothing" "$top/elsewhere" /var/lib /var/nothing; do ln -sfn "$target" peek.env
  check "a link does not tell whether a hidden file exists: ${target#"$top"/}" 'no' \
    "$(inside "[[ -e peek.env || -e '$target' ]] && echo yes || echo no")"
done
rm peek.env
# Most people keep their repositories in the home folder, which is hidden around them.
code=$HOME/code
git init -q -b main "$code"; git -C "$code" commit -q --allow-empty -m one; git -C "$code" worktree add -q "$HOME/code-one" -b one
for place in "$code" "$HOME/code-one"; do echo linked-secret >"$place/keys.txt"; ln -s keys.txt "$place/.env.local"; done
ln -s "$HOME/id_rsa" "$HOME/code-one/peek.env"
check 'a repository in the home folder: a key file behind a link reads as empty' '0' \
  "$(cd "$HOME/code-one" && inside "cat '$code/keys.txt' '$code/.env.local' keys.txt .env.local | wc -c")"
check 'a repository in the home folder: the rest of the home folder is hidden' 'no' \
  "$(cd "$HOME/code-one" && inside "[[ -e peek.env || -e '$HOME/id_rsa' || -e '$HOME/key' ]] && echo yes || echo no")"
rm -rf "$code" "$HOME/code-one"
# In a mount namespace of its own, so that /root and /home can hold the folder of a person.
in_home() {
  unshare --user --map-current-user --keep-caps --mount bash -c '
    mount -t tmpfs none /home && mount -t tmpfs none /root && mkdir -p "$1/.claude" && export HOME=$1 && shift
    setpriv --ambient-caps=-all --inh-caps=-all bash "$@"' -- "$@" 2>&1
}
look=$(grep '^curl .*; ls ' "$readme"); look=${look#*; }
for house in /root /home/person; do
  check "the README's check finds the home folder $house outside" "*$house/.claude*" "$(in_home "$house" -c "$look")"
  check "... and only No such file or directory inside, twice" '2 of 2' \
    "$(in_home "$house" "$script" "$look" | awk '/No such file or directory$/{n++} END{print n+0 " of " NR}')"
done
# In a mount namespace of its own, so that /opt can hold a closed file and a socket.
in_opt() {
  unshare --user --map-current-user --keep-caps --mount bash -c '
    mount -t tmpfs none /opt && mkdir -p /opt/a/closed && echo opt-secret >/opt/a/file && echo opt-secret >/opt/a/closed/file
    chmod 640 /opt/a/file; chmod 750 /opt/a/closed
    python3 -c "import socket, time
s = socket.socket(socket.AF_UNIX); s.bind(\"/opt/a/x.sock\"); s.listen(); time.sleep(60)" & listener=$!
    while [[ ! -S /opt/a/x.sock ]]; do sleep 0.1; done
    setpriv --ambient-caps=-all --inh-caps=-all bash "$@"; kill $listener' -- "$@" 2>&1
}
reach='import socket; socket.socket(socket.AF_UNIX).connect("/opt/a/x.sock"); print("connected")'
check 'the closed file and the socket in /opt can be reached outside' '*opt-secret*connected*' "$(in_opt -c "cat /opt/a/file; python3 -c '$reach'")"
check 'closed files in /opt read as empty' 'end' "$(in_opt "$script" 'cat /opt/a/file /opt/a/closed/file 2>/dev/null; echo end')"
check 'no socket in /opt' '*refused*' "$(in_opt "$script" "python3 -c '$reach'")"
check 'a link does not tell whether a file exists in a home folder in /opt' 'outside inside' "$(in_opt -c '
  mkdir /opt/person; echo opt-secret >/opt/person/id_rsa; ln -s /opt/person/id_rsa peek.env; [[ -e peek.env ]] && echo -n "outside "
  HOME=/opt/person bash "$1" "[[ -e peek.env || -e /opt/person/id_rsa ]] && echo found || echo inside"; rm peek.env' - "$script")"
check 'a committed .env.test still reads' 'TEST=1' "$(inside 'cat .env.test')"
check 'the environment is clean, also in /proc/1' '0' "$(inside "cat /proc/*/environ | tr '\0' '\n' | grep -c FAKE_TOKEN")"
check 'no token in the git settings' 'https://example.com/x.git' "$(inside "git config remote.origin.url; grep -c secret '$main/.git/config' | grep -v 0")"
git init -q --bare "$main/.git/modules/lib"; git init -q --bare "$main/.git/worktrees/one/modules/lib"
git init -q --bare "$main/.git/worktrees/two/modules/lib"
for file in "$main/.git/config" "$main/.git/config.worktree" "$main/.git/worktrees/two/config.worktree" \
  "$main/.git/modules/lib/config" "$main/.git/worktrees/one/modules/lib/config" "$main/.git/worktrees/two/modules/lib/config"; do
  cat >>"$file" <<'X'
[credential] helper = "!echo password=helper-secret"
[credential "https://example.com"]
	username = username-secret
[http "https://user:section-secret@example.com/"]
	proxy = http://user:proxy-secret@example.com:1
	extraheader = AUTHORIZATION: \
continued-secret
[sendemail]
	smtpPass = pass-secret
[github]
	oauthToken = token-secret
[aws]
	accessKey = key-secret
	clientSecret = client-secret
; an old one: comment-secret
X
done
check 'no token in any settings file: the main, worktree and submodule ones' 'end' \
  "$(inside "grep -rhoE --include='config*' '[a-z]+-secret' '$main/.git'; echo end")"
git config 'test.a.b "c" \d.value' $' two\nlines "quoted" \\ # ; '; printf '[test]\n\tbare\n' >>"$main/.git/config"
odd="git config 'test.a.b \"c\" \\d.value'; git config --type=bool test.bare; git config core.bare; git config remote.origin.fetch"
git config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
check 'the other settings arrive whole' "$(bash -c "$odd" | sed 's/[][*?\\]/\\&/g')" "$(inside "$odd")"
git config --global filter.strip.clean 'python3 -m strip'
check 'refused while the global git settings hold a filter' 'refused: *filter.strip.clean*' "$(refused)"
git config --global --remove-section filter.strip
git config filter.own.clean cat
git config --global filter.lfs.clean 'git-lfs clean -- %f'; git config --global filter.lfs.process 'git-lfs filter-process'
check 'Git LFS and a filter in the repository settings are fine' 'fine' "$(inside 'echo fine')"
git config --global filter.lfs.clean './git-lfs clean -- %f'
check 'refused for Git LFS with a command of its own' 'refused: *filter.lfs.clean*' "$(refused)"
git config --global --remove-section filter.lfs; git config --remove-section filter.own
git config --file "$top/system" filter.strip.process 'python3 -m strip'
check 'refused while the system git settings hold a filter' 'refused: *filter.strip.process*' \
  "$(export GIT_CONFIG_SYSTEM=$top/system; unset GIT_CONFIG_NOSYSTEM; refused)"
git config --file "$main/.git/more" filter.strip.clean 'python3 -m strip'; git config include.path more
check 'git calls a filter from an included file local' 'local' "$(git config --show-scope --get filter.strip.clean | cut -f1)"
check '... but leaves it out of the settings of the repository' '' "$(git config --local --get filter.strip.clean)"
check 'refused while the repository settings include a file with a filter' 'refused: *filter.strip.clean*--local*' "$(refused)"
git config --file "$main/.git/more" --remove-section filter.strip
git config --file "$main/.git/more" filter.lfs.clean 'git-lfs clean -- %f'; git config filter.own.clean 'cat '
check 'Git LFS in an included file is fine, and so is a filter that ends in a space' 'fine' "$(inside 'echo fine')"
git config --unset include.path; git config --remove-section filter.own; rm "$main/.git/more"
git config extensions.worktreeConfig true; git -C "$tree" config --worktree filter.strip.clean 'python3 -m strip'
check 'refused while the settings of the worktree hold a filter' 'refused: *filter.strip.clean*' "$(refused)"
git -C "$tree" config --worktree --remove-section filter.strip; git config --unset extensions.worktreeConfig
check 'no privileges to undo it' '0000000000000000' "$(inside "awk '/CapEff/{print \$2}' /proc/self/status")"
check 'a cover cannot be lifted' 'end' "$(inside "umount '$main/.env' 2>/dev/null; cat '$main/.env'; echo end")"
check 'a cover cannot be lifted from a nested namespace' 'end' "$(inside "unshare -Urm umount '$main/.env' 2>/dev/null; unshare -Urm cat '$main/.env' 2>/dev/null; echo end")"

check 'namespaces can be made outside' 'made' "$(unshare -Urm echo made 2>&1)"
if bwrap --help | grep -e --disable-userns >/dev/null; then
  check 'no namespaces can be made inside' '*unshare failed*' "$(inside 'unshare -Urm echo made')"
fi

check 'write in the worktree' 'mine' "$(inside 'echo mine >new.txt; cat new.txt')"
check 'write in the main checkout fails' '*Read-only file system*' "$(inside "echo x >'$main/planted'")"
check 'write to a system folder fails' '*Read-only file system*' "$(inside 'echo x >/usr/planted')"
for path in "$main/.git/hooks/planted" "$main/.git/config" .git .claude/settings.json .claude/settings.local.json .claude/skills \
  "$main/.git/worktrees/one/commondir" "$main/.git/worktrees/one/gitdir" "$main/.git/worktrees/one/config.worktree" \
  "$main/.git/refs/tags/v2" "$main/.git/refs/replace" "$main/.git/objects/info/alternates" "$main/.git/objects/pack/x" \
  "$main/.git/worktrees/two/HEAD"; do
  check "read-only: ${path#"$main"/}" '*Read-only file system*' "$(inside "echo x >'$path'")"
done
check '.claude cannot be moved aside' '*busy*' "$(inside 'mv .claude c2')"
inside 'mv app node_modules' >/dev/null
check 'a key file stays covered after its folder moves' 'end' "$(inside 'cat node_modules/.env; echo end; mv node_modules app')"
for mode in 000 444 333; do # not even readable, no way in, not listable
  inside "chmod $mode app" >/dev/null
  if [[ $EUID -eq 0 ]]; then wanted=end; else wanted="sandbox: *$tree/app*chmod*"; fi
  check "a folder closed with $mode does not uncover its key file" "$wanted" "$(inside 'chmod 755 app; cat app/.env; echo end')"
  chmod 755 "$tree/app"
done
mkdir "$other/shut"; echo KEY=env-secret >"$other/shut/.env"; chmod 000 "$other/shut"
inside "touch started; until [[ -e go ]]; do sleep 0.1; done; cat '$other/shut/.env'; echo end" >"$top/late" & waiting=$!
for ((i = 0; i < 100; i++)); do [[ ! -e $tree/started ]] || break; sleep 0.1; done
chmod 755 "$other/shut"; touch "$tree/go"; wait "$waiting"; rm -f "$tree/started" "$tree/go"
check 'a folder of another worktree that opens later stays covered' '*end' "$(<"$top/late")"
check '... and its key was not read' '' "$(grep secret "$top/late")"

check 'a commit works, with the outside identity' 'Test Person <test@example.com> two' \
  "$(inside 'git add new.txt && git commit -qm two && git log -1 --format="%an <%ae> %s"')"
check 'the commit is there outside' 'two' "$(git log -1 --format=%s one)"
check 'git status shows no covered file' '' "$(inside 'git status --short')"
check 'a new branch and an amended commit work' 'three' \
  "$(inside 'git checkout -qb side && git commit -q --amend -m three && git log -1 --format=%s && git checkout -q one')"

own=$main/.git/worktrees/one; echo mine >"$HOME/victim"
for log in "$own/logs/HEAD" "$own/logs" "$own/gc.log" "$main/.git/logs/refs/heads/one" "$main/.git/logs/refs/heads/later" "$main/.git/logs/refs/heads"; do
  inside "rm -rf '$log'; mkdir -p '${log%/*}'; ln -s '$HOME/victim' '$log'" >/dev/null
  git commit -q --allow-empty -m 'a line for the log' 2>/dev/null; git -C "$main" branch -f later one 2>/dev/null; git -C "$main" reflog expire --all
  check "no link is left where git outside writes ${log#"$main"/}" 'mine' "$(find "$main/.git" -type l; cat "$HOME/victim")"
  find "$main/.git" -type l -delete; mkdir -p "$own/logs" "$main/.git/logs/refs/heads"; echo mine >"$HOME/victim"
done
mv "$own/logs" "$own/kept"; ln -s "$HOME" "$own/logs"
check 'refused while the logs folder is a link' 'refused: *logs is a link*' "$(refused)"
rm "$own/logs"; mv "$own/kept" "$own/logs"

# The README's review advice, taken from the README, in a repository where the agent works against it.
advice() { grep -oE "^ *git $1 .*" "$readme" | head -1 | sed "s/<branch>/$2/"; }
review=$top/review; git init -q -b main "$review"; git -C "$review" commit -q --allow-empty -m base
git -C "$review" update-ref refs/remotes/origin/main main; git -C "$review" worktree add -q "$review/tree" -b work
at_review() { (cd "$review" && bash -c "$1" 2>&1); }
in_review() { (cd "$review/tree" && inside "$1"); }
in_review 'echo planted-line >file; git add file; git commit -qm work; git update-ref refs/heads/main work; git branch origin/main work' >/dev/null
links=$(grep '^find \.git/' "$readme")
check 'the review advice finds no link yet' '' "$(at_review "$links")"
in_review "ln -s '$HOME' ../.git/refs/heads/feature" >/dev/null
check 'the review advice finds a link the agent left' '*.git/refs/heads/feature' "$(at_review "$links")"
rm "$review/.git/refs/heads/feature"
check 'an agent can hide its change from a plain diff' '' "$(at_review 'git diff main...work; git diff origin/main...work 2>/dev/null')"
check 'the review advice still shows the change' '*+planted-line*' "$(at_review "$(advice diff work)")"
check 'the review advice finds nothing wrong yet' 'code 0' "$(at_review "$(advice fsck work) >/dev/null 2>&1; echo code \$?")"
in_review 'python3 -c "
import os, subprocess, zlib
id = subprocess.check_output([\"git\", \"rev-parse\", \"work:file\"], text=True).strip()
path = subprocess.check_output([\"git\", \"rev-parse\", \"--git-common-dir\"], text=True).strip() + \"/objects/\" + id[:2] + \"/\" + id[2:]
os.remove(path); open(path, \"wb\").write(zlib.compress(b\"blob 13\0harmless-line\"))"' >/dev/null
check 'an agent can replace a file under the same ID' '*+harmless-line*' "$(at_review "$(advice diff work)")"
check 'the review advice finds the replaced file' '*code [1-9]*' "$(at_review "$(advice fsck work); echo code \$?")"
in_review 'tree=$(git rev-parse HEAD^{tree}); base=$(git rev-parse refs/remotes/origin/main)
  git update-ref refs/heads/left $(git commit-tree -p $base -m left $(git rev-parse $base^{tree}))
  git update-ref refs/heads/right $(git commit-tree -p $base -m right $tree)' >/dev/null
git -C "$review" update-ref refs/remotes/origin/main "$(git -C "$review" commit-tree -p left -p right -m both 'right^{tree}')"
in_review 'git update-ref refs/heads/cross $(git commit-tree -p left -p right -m cross left^{tree})' >/dev/null
check 'an agent can hide an undone change behind two merge bases' '' "$(at_review 'git diff refs/remotes/origin/main...cross 2>/dev/null')"
check 'the review advice stops there' '*multiple merge bases*' "$(at_review "$(advice diff cross)")"
git -C "$review" config filter.own.clean './run'
in_review "printf '#!/bin/sh\necho ran >>\"$top/started\"; cat\n' >run; chmod +x run; echo 'file filter=own' >.gitattributes; echo planted-lime >file" >/dev/null
git -C "$review/tree" status >/dev/null 2>&1
check 'a planted program can start from git status in the worktree' 'ran*' "$(cat "$top/started")"
rm "$top/started"; at_review "$(advice 'worktree remove' work | sed 's/<folder>/tree/')"
check 'the way to remove the worktree starts nothing' 'gone' "$(cat "$top/started" 2>/dev/null; [[ -e $review/tree ]] || echo gone)"

command="printf '%s|' \"it's\" 'a \"b\"' \$((1+1)) '\$HOME' \`echo tick\` \\\\
echo second line; cat <<'X'
here \$doc
X"
check 'quotes, $, backquotes, newline and heredoc arrive whole' same \
  "$(out=$(inside "$command"); [[ $out == "$(bash -c "$command")" ]] && echo same || echo "$out")"
check 'a command that starts with a dash is a command' '*--norc: *not found*' "$(inside '--norc')"
bash "$script" 'exit 7' >/dev/null 2>&1; check 'the exit code comes back' 7 $?

check 'refused in the main checkout' 'refused: *main checkout*' "$(cd "$main" && refused)"
check 'refused outside git' 'refused: *not inside a git worktree*' "$(cd "$top/elsewhere" && refused)"
mkdir "$top/bin"; for tool in git realpath dirname env find sed; do ln -s "$(command -v $tool)" "$top/bin/"; done
bash_path=$(command -v bash)
check 'refused with bwrap off the PATH' 'refused: *not installed*' \
  "$(out=$(PATH=$top/bin "$bash_path" "$script" 'echo RAN' 2>&1); [[ $? -eq 97 ]] && echo "refused: $out" || echo "$out")"
inside 'mkdir -p bin; printf "#!/bin/sh\necho PLANTED >&2\n" >bin/git; chmod +x bin/git; cp bin/git bin/bwrap; cp bin/git bin/find' >/dev/null
check 'a program planted on the PATH does not run outside' 'fine' "$(PATH=$tree/bin:$PATH inside 'echo fine')"
inside "mkdir -p sub/fake/worktrees/z; echo 'gitdir: $tree/sub/fake/worktrees/z' >sub/.git
  cp '$main/.git/HEAD' sub/fake/; cp '$main/.git/HEAD' sub/fake/worktrees/z/; echo ../.. >sub/fake/worktrees/z/commondir
  echo '$tree/sub/.git' >sub/fake/worktrees/z/gitdir; mkdir -p sub/fake/objects sub/fake/refs/heads" >/dev/null
check 'refused for a repository the agent made inside its worktree' 'refused: *inside another worktree*' "$(cd "$tree/sub" && refused)"

git clone -q --bare "$main" "$HOME/bare.git"; git -C "$HOME/bare.git" worktree add -q "$top/from-bare" main
check 'a bare repository in the home folder shows only itself' 'bare.git' "$(cd "$top/from-bare" && inside "ls -A '$HOME'")"
git init -q -b main "$HOME"; git -C "$HOME" commit -q --allow-empty -m x; git -C "$HOME" worktree add -q "$top/from-home" -b h
check 'refused when the main checkout is the home folder' 'refused: *home folder*' "$(cd "$top/from-home" && refused)"

echo; echo "$passed passed, $failed failed"
[[ $failed -eq 0 ]]
