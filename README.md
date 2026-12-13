# ai-workspace-remote

An always-on, remotely accessible home for an
[ai-workspace](https://github.com/sebmartin/ai-workspace-plugin) containing the markdown
context across your threads that Claude Code works in.

A workspace like that is just plain files on disk. If that disk is your laptop,
the workspace is only available when the laptop is open and with you: you
cannot pick up a thread from your phone, a second machine sees nothing, and
whether any of it is backed up is a question you would rather not have to
answer.

Move it to a machine that is always running and those problems go away:

- **Work on it from anywhere.** Claude Code runs there in remote-control mode,
  so you drive it from claude.ai or the mobile app, and the session keeps
  going whether or not your laptop is awake.
- **Still just files.** The workspace is exported over SMB, so you browse and
  edit it from a desktop with any editor, exactly as if it were local.
- **Backed up.** A git snapshot goes on a schedule to whatever storage you
  mount for it: a NAS share, a second internal disk, a USB enclosure. Nothing
  has to be installed on it.
- **Not corrupted.** The agent works on local disk, not a network mount. A
  workspace is a git repo, and git over SMB or NFS gets stale `.lock` files
  and non-atomic renames. That damage is silent, and you find it when you
  need the history. Local disk is also much faster.

It is implemented as one Claude Code server, `code`, an optional Samba server
and a backup scheduler, sharing one workspace directory and deployed with
Docker Compose. One stack is named by `STACK_NAME`.

```mermaid
flowchart TB
    remote["claude.ai / mobile app"]
    desktop["IDE on laptop"]

    subgraph host["Docker host"]
        code["code"]
        smb["samba<br>optional"]
        bk["backup"]
        ws[("/workspace<br>local disk, git repo")]
        src[("/src<br>source repos<br>not backed up")]

        code <--> ws
        code <--> src
        smb <--> ws
        ws -.-> bk
    end

    mnt[("BACKUP_MOUNT<br>workspace.git<br>claude-home/&lt;role&gt;")]

    remote <--> code
    smb <-- "SMB" --> desktop
    bk == "hourly push" ==> mnt
    bk == "hourly copy" ==> mnt
```

Solid arrows are writes, dotted are reads.

Session transcripts live in the role's home rather than the workspace, so they
are copied alongside the repo rather than into it, one directory per role.

## Roles

A role is one `claude remote-control` server with its own home (Claude's
config directory and login), instructions, settings, plugins, credentials and
mounts. There is one, `code`, a general-purpose server: coding in `/src`,
thread work in `/workspace`, and plain conversation. It runs in permission
mode `auto`.

| | code |
|---|---|
| working directory | `/src` |
| `/workspace` | mounted |
| `/src` (`SRC_MOUNT`) | mounted |
| home at `/config` | `${AIWR_ROOT}/homes/code` |
| role folder at `/role`, read-only | `roles/code` |
| GitHub token | yes, from `secrets/github_token` |
| `env_file` | `roles/code/role.env` |

Dev-work can create a worktree of a repository from `/src`, and `code` is the
server that pushes to GitHub, using the token in `secrets/github_token`.

Roles stay a concept in the layout. A second server would be a new
`templates/roles/<role>/` plus a compose service.

### Role folders

`templates/roles/<role>/` is committed and holds each role's starting
`CLAUDE.md`, `settings.json` and `role.env`, plus the `Dockerfile` for `code`.
`make init` copies it to `roles/<role>/` once. After that `roles/<role>/` is
yours: `make init` never overwrites it, and `roles/` is gitignored.

Customize a role by editing `roles/<role>/` on the host, or from a laptop
over a mount of that directory. Never edit it from inside a role: the role
folder is mounted read-only at `/role`, and instructions that the agent
could rewrite are not instructions.

| after editing | run |
|---|---|
| `role.env`, or the role's `Dockerfile` | `make up` |
| `CLAUDE.md` or `settings.json` | `make restart` |

`docker compose up -d` does not recreate a container when only the contents
of a bind-mounted file change, and the entrypoint copies `CLAUDE.md` and
`settings.json` into place only when the container starts, so those two need
the restart.

### Where Claude's instructions come from

Two places, and Claude reads both.

- The role's `CLAUDE.md` is installed as managed instructions in
  `/etc/claude-code/CLAUDE.md`, owned by root and rebuilt from `/role` on
  every start. Nothing running as the `claude` user can edit it.
- The home's own `CLAUDE.md`, in `homes/<role>/`, is the one `/memory` edits.
  Starting a container never replaces it.

Settings work the same way. The role's `settings.json` becomes managed
settings, and the home's `settings.json` holds anything else, including
changes you make from inside a session. The one key a start writes in the
home's `settings.json` is `autoMemoryEnabled`, set to `false` when it is
absent, so auto memory starts off and `/memory` can turn it back on.

The `code` template's settings add `/workspace` to
`permissions.additionalDirectories`, since Claude confines its file tools to
the working directory and that role starts in `/src`.

## Design constraints

**Nothing is installed on the Docker host.** The backup jobs, the scheduler
and the Samba server all run in containers. There is no host cron, no host
smbd, no host git hook.

**Everything machine-specific lives in `.env` and `secrets/`.** The committed
files carry no paths, hostnames, users or ids from any particular machine.

**It runs from a checkout on the Docker host.** `make up` builds and starts.
There is no registry and no separate image-publishing step.

## Requirements

- A Linux Docker host with Compose 5.1 or newer.
- A workspace directory that is already a git repository.
- Storage for the backup, mounted by the OS before you start. Anything that
  holds files. Mount it with `nofail` so a missing device cannot block boot,
  and NFS with `soft` so an unreachable server cannot wedge processes that no
  timeout can rescue. For cifs, add `uid=` and `gid=` matching the user who
  runs `make init`, or the container will not be able to write.
- An `amd64` or `arm64` host. The backup image picks its supercronic build
  by architecture and has checksums for those two.
- `jq` on the host if you want `make plugins`.
- `uv` on the host if you want `make check` to run the tests.

## Quick start

Clone this onto the Docker host and run it there.

```bash
git clone https://github.com/sebmartin/ai-workspace-remote.git
cd ai-workspace-remote
make init               # asks for what it needs, then does the rest
make login              # one-time, and before the stack starts
make up
make codex-login        # optional: sign Codex in, once
```

`make login` signs the server in. It has to run before `make up`, because
the server cannot start without credentials. `ROLE` defaults to `code` for
every target that takes it. `make codex-login` is optional and works with the
stack up or down, like `make login`; see "Codex and Node".

Claude asks three other things on a first run: onboarding, whether the
working directory is trusted, and whether to enable remote control. A role has
nobody attached to its terminal, so any of them would block it forever. The
entrypoint answers them in the role's home on every start.

If the server ever starts and then does nothing, with no device appearing in
claude.ai, a new question is the likely cause. `make login` will show it.

`make init` creates `.env` for you and asks for anything it cannot work out. It
is idempotent, so run it again any time to re-check a setup.

### What it asks for

Four things, because everything else in `.env` has a working default.

| variable | what it is |
|---|---|
| `STACK_NAME` | names the Compose project, containers, images and servers in claude.ai |
| `AIWR_ROOT` | one directory holding everything this stack owns |
| `BACKUP_MOUNT` | a directory on storage the OS has already mounted |
| `COMPOSE_PROFILES` | `samba` to share the workspace over SMB, empty for no share |

`STACK_NAME`, `AIWR_ROOT` and `BACKUP_MOUNT` have no default, and if one is
missing `make up` and `make rebuild` stop before doing anything and name it.
`make init` asks about Samba as a yes or no and writes `COMPOSE_PROFILES`.

Everything else in `.env` has a working default and can be left alone.
`WORKSPACE_UID` and `WORKSPACE_GID` are written by `make init` from whoever
runs it, so they always match the files on disk.

`make init` builds this under `AIWR_ROOT`:

```
$AIWR_ROOT/
  workspace/   the git repo, shared over SMB, where the agent works
  homes/       one Claude home per role: homes/code
  src/         source repositories, unless SRC_MOUNT points elsewhere
```

`homes/` is a sibling of `workspace/` and not a child, deliberately. Inside
the workspace a home would be committed, shared over SMB and copied to the
backup. Each home holds that role's Claude settings, plugins and
`.claude.json`, mounted at `/config`.

The role folder is in the checkout, not under that root: `roles/code/`,
copied from `templates/roles/`.

The backup is not under `AIWR_ROOT`. It lives on `BACKUP_MOUNT`, which holds a
bare `workspace.git` and a `claude-home` directory with one subdirectory per
role.

### The stack name

`STACK_NAME` names the Compose project, the containers (`<stack>-code`,
`<stack>-samba`, `<stack>-backup`), the images and the server in claude.ai.
Lowercase letters, digits and dashes. Run `make down` before
changing it, then `make up`. `make down` acts on the name in `.env`, so after
an edit it no longer finds the old containers, which keep running on the same
homes. The old images stay under the old name until you remove them.

Names are fixed per checkout, so a second stack runs from a second checkout
with its own `STACK_NAME`, `AIWR_ROOT` and `SMB_PORT`, which also makes it a
way to try this out without pointing anything at a workspace you care about.

### What init does

It creates `.env` if it is missing and asks for anything it needs, including
the stack name and whether to share over SMB. It creates the tree, sets
ownership and mode, creates `homes/<role>` for each role, copies any missing
`roles/<role>/` from `templates/roles/<role>/`, creates the source directory,
takes a GitHub token if you have one, records the git identity to commit as,
makes `workspace/` a git repo if it is empty, writes a starter `.gitignore`,
generates the SMB password when Samba is on, creates the backup repo, and marks
the storage. It stops with a named problem rather than doing half of it.

It never overwrites an existing `roles/<role>/`, and never writes inside a
home that exists.

Signing in is the only step it cannot do for you, and it is the next one.

### How it knows the storage is really there

`init` leaves a `.aiwr-backup` file on `BACKUP_MOUNT`, and every job checks it
before writing.

That matters because an unmounted path is an empty directory, and Docker
creates one if it is missing. Without the check, git and rsync would write to
the Docker host's own disk and report success, and you would find out when you
needed the backup. If the file is gone, the jobs refuse to run and say so in
`WARNINGS.md`.

### Two things worth knowing

**Change anything in `.env`, then run `make up`.** Two changes need
`make down` first: `STACK_NAME` (see "The stack name") and turning Samba off
(see "Connecting over SMB"). Every setting is either a
volume mount, a port, a hostname, a command or an environment variable, and all
of those are fixed when a container is created. Nothing needs a rebuild.
A plain restart does neither; what it does pick up is in "What a restart
updates".

**The workspace filesystem needs `user.*` extended attributes.** ext4, xfs and
btrfs are fine. Samba's `streams_xattr` needs them, so pointing `AIWR_ROOT` at
an NFS mount would break the share.

## Connecting over SMB

Samba is optional. `make init` asks, and writes `COMPOSE_PROFILES=samba` to
`.env` for yes or an empty `COMPOSE_PROFILES=` for no. With it off, `make up`
starts no Samba container and needs no `secrets/smb_password`. To turn it on,
edit that line and run `make up`. To turn it off, run `make down` first, then
edit the line and run `make up`: Compose ignores a service whose profile is
off, so editing the line alone leaves a running Samba container up. `make smb` prints the address, user and
password, or says that Samba is off.

`SMB_PORT` is the host port that publishes the share, 445 by default, and
`SMB_BIND_IP` picks the host interface. Set `SMB_PORT` when something else on
the host already uses 445, which is also what lets a second stack share a
machine.

The share is tuned for macOS and Linux clients. SMB3 is the floor and
encryption is required, which both handle natively.

### Choosing your own password

`make init` generates one into `secrets/smb_password`. To use your own, edit
that file after init has created it:

```bash
$EDITOR secrets/smb_password
docker compose restart samba
```

Editing in place keeps the mode at 0600, and so does a shell redirect onto the
existing file. Creating the file from scratch would leave it 0644. Prefer an
editor over `echo mypassword > ...`, which puts the password in your shell
history. A trailing newline is fine, because the entrypoint reads the file with
a command substitution that strips it. A trailing space is not.

`make init` never overwrites a password that already exists. Samba rebuilds its
passdb from the file on every boot, which is why a restart applies a change.

### Connecting

On macOS, connect with **⌘K → `smb://<host>/workspace`**, user `claude`. When
`SMB_PORT` is not 445, add it: `smb://<host>:<port>/workspace`. The
share will not appear in Finder's sidebar. That is deliberate: NetBIOS is
disabled and there is nothing to discover. Adding Avahi would need host
networking, which conflicts with publishing the port explicitly.

Do not disable SMB signing or encryption on the client to "fix" performance.

**Windows.** Nothing here blocks a Windows client. `vfs_fruit` only engages
when a client negotiates the Apple extensions, so it stays out of the way.
Two things in [samba/smb.conf](samba/smb.conf) are worth changing
if Windows is a first-class client: add `Thumbs.db` and `desktop.ini` to
`veto files`, and lower `server min protocol` if you need to support anything
older than Windows 8, which is where SMB3 and encryption arrived.

## Plugins

Plugins are per role. Each role's `roles/<role>/role.env` sets
`CLAUDE_PLUGINS`, which Compose passes in through `env_file`. The value is
space separated, and empty means none. The template sets ai-workspace and
dev-work.

```bash
CLAUDE_PLUGINS=superpowers@anthropics/claude-plugins-official ai-workspace@sebmartin/ai-workspace-plugin#release/3 /src/my-plugin
```

That gets long, and `role.env` has no line continuation: a bare wrap or a trailing
backslash both fail with `unexpected character "@" in variable name`. Double
quotes spanning lines do work, and are easier to read:

```bash
CLAUDE_PLUGINS="superpowers@anthropics/claude-plugins-official
                ai-workspace@sebmartin/ai-workspace-plugin#release/3
                /src/my-plugin"
```

Three kinds of entry, told apart by shape:

| entry | source |
|---|---|
| `/src/my-plugin` | a directory you are working in |
| `name@owner/repo#ref` | a plugin repo at a branch, tag or commit |
| `name@source` | a marketplace, installed by version |

Then `make up` to recreate, and `make plugins` to confirm what is live in each
role.

### A directory you are working in

A plugin being worked on is not in any marketplace, so the container generates
one, symlinking each path into it. The path needs a `.claude-plugin/plugin.json`,
and the `name` in it is the name the plugin is installed under.

**Reinstalled from disk on every start, so edits take effect on `make restart`
rather than on save.** Installing copies the plugin into the config directory
under its version number, and `plugin update` only notices a bumped version, so
a plugin edited without a version bump otherwise reports "already at the latest
version" and keeps serving the old copy.

### A plugin repo at a ref

For a plugin that has no marketplace, or one you want pinned. Claude installs
plugins as `name@marketplace`, only from a registered marketplace, never
straight from a repo URL, and nothing in the CLI takes a git ref. So the
container writes the repo and ref into the manifest it generates.

The ref is a branch, a tag, a full 40 character commit, or `HEAD` for the
default branch. A short commit does not work, and neither does putting a commit
where a branch goes: they are different fields in the manifest, so the
entrypoint looks at the value and writes whichever one fits.

On every start the ref is resolved with `git ls-remote` and compared against
the commit that is installed. They differ, it reinstalls. They match, it does
nothing. That comparison is what makes pushing to a branch and restarting pick
up the new commit, since `plugin update` would otherwise report "already at the
latest version". If the ref cannot be resolved, nothing is uninstalled and the
installed copy keeps working, so a network outage at boot does not cost you the
plugin.

This is how the workspace plugin is normally installed, and a fork is the same
entry with a different repo.

### A marketplace

A released plugin has a version number, so nothing needs pinning. The source is
a GitHub repo, a URL or a path, and the container registers it before
installing.

A marketplace's name comes from its own manifest rather than its path, so the
entrypoint reads back the name that registering recorded. A bare name with no
slash, like `superpowers@claude-plugins-official`, is taken as a marketplace
already registered in the container. `claude plugin marketplace list` shows
those.

### Removing one

Drop it from the role's list and run `make up`. Anything the container installed that is no
longer listed is uninstalled on the next start.

Anything you install by hand inside a role with `claude plugin` persists
in the role's home, but it is not recorded anywhere, so prefer the
setting above for anything you would want back after a rebuild.

## Source code, for coding work

Claude works on source code in `/src`, which is `src/` under `AIWR_ROOT` by
default. Set `SRC_MOUNT` only if your code lives somewhere else:

```bash
SRC_MOUNT=/srv/src
```

Either way it is a sibling of `workspace/` and not inside it. That is what
keeps it out of the hourly snapshot and the SMB share, since both of those
mount `$AIWR_ROOT/workspace` specifically rather than the root. It is also
mounted only into `code`, so the backup container cannot see it at
all.

The consequence is the thing to know: **`/src` is not backed up.** Nothing on
`BACKUP_MOUNT` covers it. Work that has not been pushed exists only on this
machine, and only until the disk does not. Push branches as you go.

### Working with GitHub

`code` has the token, so it can clone private
repositories, push or open pull requests.

`gh` is in the image, from GitHub's own apt repo rather than Debian's, which
ships a version from early 2024. With a token the agent can clone, branch,
push and open pull requests from `/src`.

The token goes in `secrets/github_token`, which `make init` asks for and
always creates, empty if you skip it. Compose mounts it as a secret into `code`
only, and the entrypoint reads it into `GH_TOKEN` only when it is not empty. An empty file
means this deployment has no GitHub access, which is a valid way to run:
public clones still work, and only authenticated operations fail.

The entrypoint exports the token as `GH_TOKEN` for the server's own sessions,
and also runs `gh auth login --with-token`, which stores it in plain text in
`~/.config/gh/hosts.yml` inside the `code` container. That path is outside the
home, so it is not backed up. It is rebuilt from the secret on every start and
gone after a recreate. The login is what lets a shell from `make shell` use
`gh`, because `docker compose exec` does not get `GH_TOKEN`. The image points
git's credential helper at `gh`, so `git push` uses the same token.

Use a fine-grained token limited to the repositories you want.
[This link](https://github.com/settings/personal-access-tokens/new?name=ai-workspace-remote&contents=write&pull_requests=write)
prefills the name and the two permissions it needs, `Contents: write` and
`Pull requests: write`, leaving you to pick the repositories. `make init`
prints it too.

**Those permissions also allow merging.** There is no token scope that grants
"open pull requests but never merge", because merging needs the same two
permissions as pushing a branch. If you want that guarantee, protect the
branch and require a review. Instructions to an agent are a convention, not
an enforcement.

Anyone with a shell in the container can read the token, for example with
`docker compose exec code gh auth token`. It stays out of `docker inspect`,
which is what the file mount buys.

### Who commits

Git needs an author, and the container has none of its own, so a commit under
`/src` fails without this.

```bash
GIT_USER_NAME=Your Name
GIT_USER_EMAIL=you@example.com
```

`make init` fills both in from the git config of whoever runs it, so there is
normally nothing to set. A value already in `.env` is left alone.

They are written to the container's git config at startup rather than left in
the environment, so they also apply to a shell opened with `make shell ROLE=code`.

### How Claude knows about it

Two things.

`code` starts in `/src`, which is its working directory, so Claude's file
tools reach it. `/workspace` is outside that directory, so the role's
`settings.json` adds it to `permissions.additionalDirectories`, which applies
to every session including the ones remote-control spawns. That is why it is a
setting rather than `--add-dir` on the command line.

The role's `CLAUDE.md` says what the server is for. Nothing otherwise says
what the source directory is for, so `make init` also writes a starter
`CLAUDE.md` at the root of it. **It only does this when
there is no `CLAUDE.md` there.** One that already exists explains how you
actually use the directory, so it wins and is never touched.

## The names in claude.ai

The server registers under the name `<stack>-code`, from `STACK_NAME`. The
name is the **container hostname**:
Claude Code sends `os.hostname()` as `machine_name` when it registers, and no
environment variable or config key overrides it. Leave the hostname unset and
you get Docker's generated container ID, which is where a bare hex string
comes from.

Run `make down` before changing `STACK_NAME`, then `make up`. The hostname is
fixed when a container is created, and the new name starts a new Compose
project, so `make up` alone leaves the old containers running.

Auto-generated *session* names inside a server get the hostname as a prefix
too, which falls out of the same setting.

## Session survival across restarts

A restart brings back the sessions the previous
server was serving, for roughly four hours after it stopped. Three things
make that work, and all three are easy to break:

- **The working directory is fixed.** Transcripts are stored under a
  directory keyed on the working directory with `/` replaced by `-`, so `/src`
  becomes `-src`, and `/workspace` stays mounted at that path too. It is
  hardcoded rather than offered as a setting, because changing it would
  orphan every existing session.
- **The role's home is persisted.** Transcripts, credentials and plugin
  state live in `homes/<role>`, with onboarding and trust in its
  `.claude.json`. `~/.local` is not persisted, so a recreate reverts Claude to the
  image's version.
- **`init: true` plus `exec`.** Without tini, `claude` is PID 1 and discards
  SIGTERM, so every stop waits out the grace period and then SIGKILLs
  mid-transcript.

The entrypoint never passes `--no-create-session-in-dir`, which would forfeit
the re-serve behaviour, and leaves `--name` unset by default for the same
reason.

The server's sessions are under `-src`, since its directory is `/src`. Check
what is on disk with:

```bash
docker compose exec code ls /config/projects/-src/
```

### Where Claude's state lives

`CLAUDE_CONFIG_DIR=/config`, backed by one directory bind mount per role. That
puts `settings.json`, `plugins/` and `.claude.json` together in
`$AIWR_ROOT/homes/<role>`, so everything Claude records persists. Codex's
state is in `/config/codex`, in the same home.

The home itself is deliberately not mounted. Mounting it would hide
`/home/claude/.local`, where Claude and `uv` are installed. Mounting the two
config paths individually does not work either, because `.claude.json` is
rewritten by rename and a single-file bind mount cannot be replaced, so
anything written there is lost. `~/.local` and `~/.nvm` are not persisted, so
a recreate reverts Claude, Codex and Node to the versions in the image; the
entrypoint updates Claude and Codex again on the next start. `make rebuild`
moves the image's versions forward.

## Backup and restore

Three jobs, run by supercronic inside the backup container as the workspace
uid, so nothing it writes is root-owned.

| job | default | what it does |
|---|---|---|
| `commit` | hourly | push every branch to `BACKUP_MOUNT`, plus a `backup` ref holding uncommitted work |
| `transcripts` | hourly | copy each role's session transcripts to `BACKUP_MOUNT` |
| `maintain` | weekly | `git fsck` the backup, then `git gc` both repos |

**Uncommitted work goes on a `backup` ref that is rewritten, not appended
to.** It is always exactly `HEAD` plus one commit containing whatever is not
committed yet, so the only blobs it keeps alive are the current uncommitted
diff. Yesterday's half-finished edits become unreachable the moment the ref
moves, and a later `gc` reclaims them. When the worktree is clean the ref just
points at `HEAD`.

Both repos use git's default two-week prune expiry, never `--prune=now`. Git
will not prune an object younger than that precisely so a concurrent writer
that has created an object but not yet pointed a ref at it stays safe, and
relying on that is why these jobs need no locking of their own.

That bounds the cost. A naive append-only snapshot chain would keep every
intermediate state the agent ever wrote, forever, and the only way back would
be rewriting history. Here nothing accumulates beyond a fortnight, so the
schedule is free to be as frequent as you like.

An idle tick does nothing at all. Both commit dates are pinned to the
parent's and the message carries no timestamp, so an unchanged tree hashes to
the same commit every run. The ref does not move and the push is a no-op, with
no bookkeeping needed to work that out.

The job uses git plumbing against a private index, so it never touches your
checked-out branch, your index or `HEAD`, and cannot collide with a git
command you run in the workspace. It pushes by path rather than through a
configured remote, because a remote keeps a tracking ref whose
reflog records every force-push, and those entries would hold every
superseded commit alive in the workspace repo.

The `backup` ref is force-pushed first, then real branches with `--all`,
fast-forward only. Order matters: `--all` legitimately fails after you amend
or rebase a branch that has already been backed up, and pushing it first would
take the snapshot down with it. The job refuses to run if a local branch named
`backup` exists, since that would collide with the ref it force-pushes.

`push --all` runs on every tick, because a commit you make by hand moves a
ref without touching a single file and would otherwise never leave this disk.
It is a no-op when there is nothing new. The job also keeps the backup repo's
`HEAD` pointing at the same branch as the workspace, since `git init --bare`
leaves it at `refs/heads/master` and a clone of the restored copy would
otherwise check out nothing.

**The backup target needs nothing installed on it.** It only ever receives
files. Ordering is git's problem now rather than a copying tool's: `push`
writes objects before the refs that name them, as a protocol guarantee, so
there is no window where the copy references something that is not there yet.

**Git runs against whatever you mounted.** This is the deliberate trade for
not needing SSH. Ref updates on the backup take git's own `.lock` files on
that filesystem, which cifs and nfs handle for a single serialized writer, and
that is what this is. The visible failure mode is a stale
`refs/heads/backup.lock` after an interrupted push, which blocks later pushes
until you delete it. It shows up in `WARNINGS.md`.

**The weekly fsck is not optional**, and it now checks the real backup rather
than a local copy of it. It runs before the repack, not after, because on an
already-corrupt repo a broken ref can make live objects look unreachable and a
repack would then delete them. A failed fsck skips the repack and writes a
warning. Snapshots keep being written, because refusing them would only
guarantee that the newest work exists nowhere.

**Failures are loud, in the place you are already looking.** A failing job
writes `WARNINGS.md` into the root of the workspace, saying what broke and how
to fix it, and deletes it once the job succeeds again. The container also
reports unhealthy while that file exists, but a file in the workspace is seen
by whoever is working there, and an unhealthy container is seen by nobody.

### WARNINGS.md

When a backup job fails it writes `WARNINGS.md` into the root of the
workspace, with a section per failing job saying what broke and the command
that fixes it. The job removes its own section when it next succeeds, and the
file is deleted once the last section goes. Its absence means everything is
working.

It is gitignored, so it never enters a snapshot. That is not tidiness: the
file carries a timestamp, and in the tree it would change the commit every
hour and defeat the no-op idle tick.

### Transcripts are handled separately, and carefully

Session transcripts live in each role's home, not the workspace, so the git
backup does not cover them. They are copied alongside the repo rather than
into it, into `claude-home/<role>/` for every directory under `homes/`: they are append-only JSONL that grow steadily, and committing them
every cycle would store a fresh full blob of a growing file each time.

**The rsync filter is an allowlist ending in `--exclude='*'`.** An exclude
list would be correct only for the files that exist today and would silently
start copying anything a future release adds to `~/.claude`. Copied:
`projects/`, `todos/`, `file-history/`, `history.jsonl`, and the two small
plugin manifests. Everything else is excluded by default, including
`.credentials.json`, `settings.json` (which can carry an `env` block with API
keys) and the plugin cache.

No environment variable widens that set. The paths are hardcoded in the
script, the source is mounted read-only, and before every real run a
`--dry-run` pass checks what rsync intends to send and aborts the job if any
filename looks like credential material. Nothing transfers if that trips.

There is no `--delete` on this job: if Claude prunes an old session locally
you still want the copy, which is exactly the case it insures against. The
archive grows, so keep an eye on it.

### Restoring

The backup is a bare git repository with two branches.

- `main` is what you committed by hand.
- `backup` is `main` plus one commit holding everything not yet committed.
  This is the newer of the two.

To get everything back, in the state it was in:

```bash
git clone $BACKUP_MOUNT/workspace.git restored
cd restored
git checkout origin/backup -- .
git reset
```

That checks out `main`, overlays the files from `backup`, and unstages them,
so `git status` shows the uncommitted work as uncommitted. No branch is
moved, so the restored copy can still be pushed back.

If you only want the files and do not care about the history,
`git clone -b backup` is enough.

Transcripts are in `claude-home/<role>/` beside the repository. Copy each
role's into `$AIWR_ROOT/homes/<role>`.

Do this once before relying on it.

## What a restart updates

The server can be restarted from Portainer, with `docker restart`, or with
`make restart`. All three stop the container and start it again, and the
entrypoint does the same on every start:

- `claude update` brings Claude Code to the current version.
- Codex is updated through npm as the `claude` user. If that fails, for
  instance when offline, the start goes on and the log says
  `WARNING: could not update codex`.
- The role's `CLAUDE.md` and `settings.json` are installed from `/role` as
  managed files in `/etc/claude-code`, outside the home, so an edit to
  `roles/code/CLAUDE.md` or `roles/code/settings.json` takes effect.
- Plugins in `CLAUDE_PLUGINS` are installed or updated, by kind of entry:

| Entry | What a restart does | What it is for |
|---|---|---|
| `name@owner/repo` or `name@marketplace` | installs a new version when the marketplace has one | a released plugin. The owner bumps the version when they merge. |
| `name@owner/repo#branch` | reinstalls when the branch's commit moves, version or not | trying a plugin from a branch before it merges, or tracking a release branch |
| `name@owner/repo#<40-character sha>` | nothing; it is pinned | holding a plugin at one commit |
| `/src/dir` | reinstalls from the directory on every start | live editing |

A repo without a `marketplace.json` can only use the `#branch` form.

What a restart does not pick up:

- **An edit to `role.env`.** Compose reads `env_file` only when it creates the
  container, so this needs `make up`, which recreates without rebuilding.
  Claude's login lives in the mounted home and survives a recreate.
- **gh, uv, apt packages and Node.** These are part of the image and move
  forward only on `make rebuild`.

## Codex and Node

Codex is installed in the image under nvm's Node and is updated on every
start, as above. It signs in once, with a device code:

```bash
make codex-login
```

That prints a link and a code to open on another device. The login lives in
`/config/codex` (`CODEX_HOME`), in the mounted home, so it survives a recreate.
`auth.json` is never copied to the backup: the transcript filter refuses it.

nvm and Node 24 are in the image, with `node`, `npm` and `npx` on `PATH`
without sourcing `.bashrc`. A project's `.nvmrc` selects another version
through nvm. There is no Playwright browser in the image: a project installs
its own with `npx playwright install`. The apt `chromium` is there for the
system libraries a browser needs.

Codex and Node are in `~/.nvm`, which, like `~/.local`, is not persisted. A
recreate returns them to the image's versions, and the next start updates
Codex.

## Operations

```bash
make ps          # container status, plus the backup container's health
make logs        # follow
make restart     # restart code: updates Claude Code, Codex and plugins (see "What a restart updates")
make plugins     # which plugins and versions are live
make login       # sign Claude in, once
make codex-login # sign Codex in, once, with a device code
make shell       # a shell in code
make smb         # the SMB address, user and password, when Samba is on
make init        # set up, or re-check, everything .env describes
make backup-now  # force a snapshot and a transcript copy
make rebuild     # refresh base images and apt packages
make check       # validate the compose file and the shell scripts, and run the tests
```

`make up` builds anything stale and starts the stack, so it is also how you
apply a change to a Dockerfile, a `role.env` or an entrypoint. `make restart`
does not, because the entrypoint is copied into the image rather than read
from disk.

### After pulling a new version

Run `make init` before `make up`. It is idempotent, and it is what creates
anything a new version expects that your existing tree does not have. If
something required is missing, `make up` stops and names the variable rather
than starting a half-configured stack.

Use `docker compose exec`, never `docker attach`. Attaching to a `tty: true`
container running the remote-control server drops you into its stdio, and a
stray Ctrl+C stops the server and kills live sessions.

What a restart updates, and what needs `make up` or `make rebuild`, is in
"What a restart updates".

A deployment from the two-server version should run `make down` before
`make up`. `make down` removes the old `chat` container, which Compose
no longer has a service for. `roles/chat` and `homes/chat`
may remain. They are harmless, and `homes/chat` is still mirrored by the
transcript backup.

## Migrating an existing workspace

If you already have a workspace somewhere else - a laptop directory, a network
share - move it in rather than starting empty.

Do it between `make init` and `make up`.

1. Stop anything that writes to it, and unmount it everywhere it is mounted,
   so nothing writes into the source mid-copy.
2. `rsync -a` the old workspace over `$AIWR_ROOT/workspace`, including its
   `.git`. Copy to the Docker host directly rather than through a laptop that
   has the old location mounted.
3. Run `git status && git log --oneline -5 && git fsck`. All clean before you
   go on. Then `git gc`. A repo that has lived on a network filesystem for
   months will usually repack down a long way.
4. Move the old `~/.claude` and `~/.claude.json` into `$AIWR_ROOT/homes/code`
   so auth and plugin state carry over.
5. `make init` again. It fixes ownership and modes over `workspace/`, and
   leaves the repo and the `.gitignore` alone now that they exist. It does not
   write inside a home, so the files you copied into `homes/code` must already
   belong to the uid in `.env`.
6. `make login` if no login came over, then `make up`.
7. Only then rename the old copy rather than deleting it, and leave it a week.

## Known limitations

**Two uncoordinated writers.** Claude and whoever is editing over SMB can
both write the same file.
Oplocks and SMB2 leases are disabled so a client cannot serve stale cached
data for a tree the container writes behind Samba's back, but that prevents
stale reads, not lost updates. There is no fix at this layer. The hourly
snapshot is the safety net.

**If the storage is not mounted, nothing is backed up anywhere.** There is no
intermediate copy on the Docker host to fall back on. The `.aiwr-backup`
marker is what makes that loud rather than silent: the jobs refuse to run and
`WARNINGS.md` says so. But if you unmount the storage and ignore the warning,
snapshots simply stop.

**The agent can delete the workspace's git history.** `.git` lives inside the
tree and the backup container runs as the same uid Claude does, so nothing
prevents it. The copy on `BACKUP_MOUNT`, up to an hour stale, is the recovery.
Moving the git directory somewhere the session cannot reach is real work and
is deferred.

**One disk holds the live copy.** The Docker host's disk is a single point of
failure. The backup is an hourly RPO plus git's integrity checking, not
replication. That is a reasonable trade for text you can regenerate a few
minutes of, and a bad one if you were expecting redundancy. If the workspace
previously lived on a NAS with RAID, be aware you have traded that for this.
Whether the backup is on a different machine is now your choice, since any
mount will do. A second internal disk does not survive what takes the box out.

**`/src` is not backed up.** It is a sibling of `workspace/`, and the backup
container mounts `workspace/` rather than the root, so nothing there reaches
it. Pointing the existing mechanism at it would not work either: that is a git
journal, and source repositories carry their own nested `.git`, which a
containing repository cannot track. Backing them up needs a different one, and it has not been built, so
unpushed work under `/src` has no copy anywhere. It also has a question
attached: a source tree holds `.env` files and other credentials, and
`BACKUP_MOUNT` is append-only, so anything written there cannot be retracted.

**`secrets/` and `.env` are the security perimeter.** `secrets/` holds the SMB
password and, if you set one, a GitHub token that can push and open pull
requests, which only `code` receives. `.env` holds paths. Both are gitignored,
and so is `roles/`.

## Troubleshooting

| symptom | cause |
|---|---|
| Old containers still running after `STACK_NAME` changed | `make down` acts on the name in `.env`, so it no longer finds them. Put the old name back in `.env`, run `make down`, then set the new name and `make up` |
| Role up, nothing in claude.ai | blocked on a prompt. `docker attach <stack>-<role>` to see it, answer, detach with Ctrl+P Ctrl+Q, not Ctrl+C |
| Role still follows old instructions or permissions | `CLAUDE.md` and `settings.json` are copied into place at start. Run `make restart` |
| Sessions do not come back after a restart | more than ~4h elapsed |
| `make plugins` shows `enabled: false` | the same plugin name is installed from two marketplaces |
| Stop takes the full grace period | SIGTERM is not reaching claude, check `init: true` |
| Share not visible in Finder | expected, connect with ⌘K, there is no discovery |
| Backup container unhealthy | read `WARNINGS.md` in the workspace, which says which job failed and why |
| The server restarting in a loop on first run | no credentials yet. Run `make login`, which does not need the stack up |
| `make smb` says Samba is off | `COMPOSE_PROFILES` in `.env` does not include `samba`. Set it, then `make up`. To turn Samba off, run `make down` before editing the line, or the container keeps running |
| `dest_missing` in the logs | `BACKUP_MOUNT` has no `.aiwr-backup` marker, so the storage is not mounted. Mount it, then `make init` |
| `cannot lock ref 'refs/heads/backup'` | a stale `.lock` in `$BACKUP_MOUNT/workspace.git` after an interrupted push. Delete it |
| `guard_tripped` in the logs | the transcript filter would have sent credential material, so nothing was transferred |

## License

MIT. See [LICENSE](LICENSE).
