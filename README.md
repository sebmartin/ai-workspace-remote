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

## Stacks and roles

A **role** is one Claude Code remote-control server. It has its own home (the
Claude config directory and login), image layer, credentials, mounts, plugins,
settings and instructions. A **stack** is a complete environment: one
workspace, a set of roles that share it, a backup, and an SMB share of the
workspace. Stacks share nothing with one another except the host, the Docker
daemon and one Samba process that serves a share per stack.

Two role templates ship in `templates/roles/`:

- `chat` is for conversation and thread work in `/workspace`. It has no GitHub
  token.
- `code` starts in `/src` with `/workspace` mounted as well, has its own login,
  the GitHub token, and the ai-workspace and dev-work plugins.

One checkout manages every stack, and every stack runs the same code, so
upgrading them together is intended. The stack's name is its folder name under
`stacks/`. It is the Compose project name and the prefix of every container,
image and hostname in the stack: `personal-chat`, `personal-code`,
`personal-backup`, `personal-claude-base`.

```mermaid
flowchart TB
    remote["claude.ai / mobile app"]
    desktop["IDE on laptop"]

    subgraph host["Docker host"]
        subgraph stack["one stack, e.g. personal"]
            chat["personal-chat"]
            code["personal-code"]
            bk["personal-backup"]
            ws[("/workspace<br>local disk, git repo")]
            src[("/src<br>source repos<br>not backed up")]
            homes[("homes/&lt;role&gt;<br>logins, transcripts")]

            chat <--> ws
            code <--> ws
            code <--> src
            chat <--> homes
            code <--> homes
            ws -.-> bk
            homes -.-> bk
        end
        smb["samba<br>one share per stack"]
        smb <--> ws
    end

    mnt[("BACKUP_MOUNT<br>workspace.git<br>claude-home/&lt;role&gt;/")]

    remote <--> chat
    remote <--> code
    smb <-- "SMB" --> desktop
    bk == "hourly push and copy" ==> mnt
```

Solid arrows are writes, dotted are reads. A second stack looks the same, with
its own containers, workspace, homes and backup, and a second share on the one
Samba.

Session transcripts live in each role's home rather than the workspace, so they
are copied alongside the repo rather than into it.

### Layout

```
aiwr                         the command (Python, run through uv)
claude/                      base image and entrypoint
backup/                      backup image and scripts
samba/                       Samba image, entrypoint and the smb.conf template
compose/                     the shared Compose definitions
templates/                   committed, generic
  stack/stack.env              a stack's settings, with defaults
  roles/chat/                  compose.yml, role.env, settings.json, CLAUDE.md
  roles/code/                  the same, plus a Dockerfile layer
host.env                     gitignored: Samba user, bind address, timezone
secrets/smb_password         gitignored: the host's Samba password
stacks/                      gitignored, edited in place
  personal/
    stack.env                  this stack's settings
    secrets/                   github_token_code and any other role secrets
    roles/chat/  roles/code/   copied from the templates
```

Nothing under `stacks/`, `host.env` or any `secrets/` directory is committed.
A stack's runtime state lives under its own root on the host, outside the
checkout:

```
$AIWR_ROOT/
  homes/<role>/  the role's live config directory: login, transcripts, the
                 home's own CLAUDE.md and settings.json
  workspace/     the git repo, shared over SMB, unless WORKSPACE_PATH points
                 elsewhere
  src/           source repositories, unless SRC_MOUNT points elsewhere
```

`homes/` is a sibling of `workspace/` and not a child, deliberately. Inside the
workspace it would be committed, shared over SMB and copied to the backup.

## Design constraints

**Nothing is installed on the Docker host** beyond `uv`, Docker with Compose,
and `git`. The backup jobs, the scheduler and the Samba server all run in
containers. There is no host cron, no host smbd, no host git hook.

**Everything machine-specific lives in `host.env`, `stacks/` and `secrets/`.**
The committed files carry no paths, hostnames, users or ids from any particular
machine.

**It runs from a checkout on the Docker host.** `./aiwr up` builds and starts.
There is no registry and no separate image-publishing step.

## Requirements

- `uv`. The `aiwr` command runs through it, with nothing else to install.
- Docker with Compose.
- `git`.
- A workspace directory that is already a git repository, if you point a stack
  at an existing one. A new stack creates its own.
- Storage for the backup, mounted by the OS before you start. Anything that
  holds files. Mount it with `nofail` so a missing device cannot block boot,
  and NFS with `soft` so an unreachable server cannot wedge processes that no
  timeout can rescue. For cifs, add `uid=` and `gid=` matching the stack's
  `WORKSPACE_UID` and `WORKSPACE_GID`, or the backup container will not be able
  to write.

## Quick start

Clone this onto the Docker host and run it there.

```bash
git clone https://github.com/sebmartin/ai-workspace-remote.git
cd ai-workspace-remote
./aiwr init                   # once per host: the Samba user and password
./aiwr init personal          # creates the stack and asks for what it needs
./aiwr login personal chat    # one-time per role, and before the stack starts
./aiwr login personal code
./aiwr up personal
```

`./aiwr login` signs a role in. It has to run before `./aiwr up`, because a
role cannot start without credentials.

Claude asks three other things on a first run: onboarding, whether the
working directory is trusted, and whether to enable remote control. A role has
nobody attached to its terminal, so any of them would block it forever. The
entrypoint answers them in the home's config file on every start.

If a role ever starts and then does nothing, with no device appearing in
claude.ai, a new question is the likely cause. `./aiwr login <stack> <role>`
will show it.

### Commands

| command | what it does |
|---|---|
| `./aiwr init` | Sets up or re-checks the host: the Samba user, the password in `secrets/smb_password`, the bind address and the timezone, in `host.env`. |
| `./aiwr init <stack>` | Creates the stack from `templates/stack` if missing, asking for what has no default, then re-checks and prepares it: directories, the workspace as a git repo, the backup repo, and each role's home and secrets. Run it again any time. It asks only for what is missing. |
| `./aiwr add-role <stack> <role> [--from <template>]` | Copies a role template into the stack under a new name and creates its home and secret files. |
| `./aiwr up / down / restart / build / logs / ps [<stack> [<role>...]]` | Runs Compose for one stack, or for some of its roles. With no stack named, it acts on every stack and on Samba. |
| `./aiwr login <stack> <role>` | Signs a role in, once. |
| `./aiwr shell <stack> <role>` | A shell in a running role. |
| `./aiwr plugins <stack> <role>` | Which plugins and versions are live in the role. |
| `./aiwr backup-now <stack>` | Runs the stack's commit and transcript jobs once. |
| `./aiwr smb` | Prints each share's address, the user and the password. |
| `./aiwr check` | Validates every stack's Compose config and the Samba config, and runs shellcheck and the tests. |

`./aiwr up` builds anything stale and starts the stack, then brings Samba up
with a share for every stack. It is also how you apply a change to a
Dockerfile, an entrypoint or a role's `compose.yml`. `./aiwr restart` does not
rebuild, because the entrypoint is copied into the image rather than read from
disk.

`./aiwr down <stack>` leaves Samba and that stack's share running. The share
goes when the stack's folder is removed and `./aiwr up` runs again. Run
`./aiwr down <stack>` before you delete a stack's folder. Once the folder is
gone, aiwr cannot reach that project, so its roles and backup keep running under
`restart: unless-stopped` and keep writing the workspace and backup target, and
`./aiwr ps` and `./aiwr down` neither show nor stop them.

### Creating a stack

```bash
./aiwr init personal
```

It asks for the values that have no default:

| variable | what it is |
|---|---|
| `AIWR_ROOT` | one directory holding everything this stack owns |
| `WORKSPACE_PATH` | the workspace, defaulting to `$AIWR_ROOT/workspace` |
| `SRC_MOUNT` | the source folder, defaulting to `$AIWR_ROOT/src` |
| `BACKUP_MOUNT` | a directory on storage the OS has already mounted |
| `WORKSPACE_UID`, `WORKSPACE_GID` | who owns the stack's files, see below |

Everything else in `stacks/<stack>/stack.env` has a working default.
`GIT_USER_NAME` and `GIT_USER_EMAIL` are filled in from the git config of
whoever runs init. It then adds the `chat` and `code` roles, and asks for the
`code` role's GitHub token. Every answer is checked before anything is
written, and it stops with a named problem rather than doing half of it.

Names are one to 20 characters: a lowercase letter, then lowercase letters,
digits or hyphens. The 20 keeps `<stack>-<role>` within hostname limits. A
stack cannot be called `global`, `homes` or `printers`, which are Samba's own
section names, since the stack's name is its share name. A role cannot be
called `backup`, `claude-base`, `samba`, `projects`, `todos`, `file-history` or
`plugins`.

**The command refuses a stack whose `SRC_MOUNT` contains this checkout.** The
`code` role mounts `/src` writable, so it could otherwise rewrite the roles and
read `secrets/`.

### Adding a role

```bash
./aiwr add-role personal review --from code
```

`--from` defaults to the template of the same name. A template refers to its
own role name through a placeholder that `add-role` fills in, so the copy works
with no hand edits. The new role is part of the stack at once: every folder in
`stacks/<stack>/roles/` is, so there is nothing else to register. Then run
`./aiwr login personal review` and `./aiwr up personal`.

Template changes do not flow into roles already copied. To carry one over, edit
the role by hand, or ask Claude to compare the two.

### Who owns the files

`WORKSPACE_UID` and `WORKSPACE_GID` are the owner of everything the stack
writes, and the containers run as them. aiwr never runs a recursive `chown` and
never chowns an existing directory, so an existing root, workspace or source
folder must already be owned by that uid.

- **`personal` keeps the old uid and gid** of the setup it replaces, so the
  existing workspace needs no `chown`.
- **Later stacks get their own.** `init` suggests the lowest id from 10000 that
  no user, group or stack uses. The stack's root is created at mode 0700, so
  each stack's files have a distinct owner on the host and cannot be read by
  the others.

When the uid is not yours, `aiwr` creates the files as that uid through `sudo`,
using bare numeric ids, and creates no accounts on the host. It checks that this
works before writing anything. Pass your own uid if you would rather not use
`sudo`.

### What init does

It creates the tree, sets ownership and mode on what it created, creates the
source directory, makes the workspace a git repo if it is empty, writes a
starter `.gitignore` and a first commit, creates the backup repo, marks the
storage, and creates each role's home and secret file. Running it again changes
nothing that is already right. It inspects an existing workspace with read-only
git commands, so an existing repo is left as it is.

`./aiwr login` is the only step it cannot do for you, and it is the next one.

### How it knows the storage is really there

`init` leaves a `.aiwr-backup` file on `BACKUP_MOUNT`, and every job checks it
before writing.

That matters because an unmounted path is an empty directory, and Docker
creates one if it is missing. Without the check, git and rsync would write to
the Docker host's own disk and report success, and you would find out when you
needed the backup. If the file is gone, the jobs refuse to run and say so in
`WARNINGS.md`.

### Two things worth knowing

**Change anything in a stack's files, then run `./aiwr up <stack>`.** Every
setting is either a volume mount, a port, a hostname, a command or an
environment variable, and all of those are fixed when a container is created.
Nothing needs a rebuild. `./aiwr restart` does neither, which is why it is only
for picking up a new Claude version, or new plugin commits on a ref or in
`/src`.

**The workspace filesystem needs `user.*` extended attributes.** ext4, xfs and
btrfs are fine. Samba's `streams_xattr` needs them, so pointing `WORKSPACE_PATH`
at an NFS mount would break the share.

## Customizing a role

Edit `stacks/<stack>/roles/<role>/` in the checkout: `compose.yml`, `role.env`,
`settings.json`, `CLAUDE.md` and, for `code`, the `Dockerfile` where the
role's toolchains go. Do it by hand, or by asking Claude in the checkout on the
host or on a laptop. **Never do it from inside a role.** A role does not have the
checkout mounted, only its own role folder, read-only at `/role`, and that is on
purpose: a role that could rewrite roles could give itself anything.

Then `./aiwr up <stack> <role>` to apply it.

### Where instructions come from

Claude reads instructions from two places, and both apply.

1. **The role's `CLAUDE.md`**, as managed instructions. On every start the
   entrypoint copies it to `/etc/claude-code/CLAUDE.md`, as root, before it
   drops privileges, so the agent cannot edit it. Remove the file from the
   role folder and the next start removes the copy. Claude loads it before the
   user-level file.
2. **The home's own `CLAUDE.md`**, in `homes/<role>/`. This one belongs to
   Claude and to you: `/memory` edits it. Nothing in this repo ever writes it.

The role's `settings.json` works the same way, as managed settings. It is
copied into `/etc/claude-code/managed-settings.d/` on every start. Managed
settings win on the keys they set, and nothing in the home can override one.
Array keys such as `permissions.additionalDirectories` are concatenated with
the home's and deduplicated. The home's own `settings.json`, which `/config`
and permission prompts edit, still applies for every key the role does not set.

**Auto memory is a home default and not a managed setting.** On start the
entrypoint adds `autoMemoryEnabled: false` to the home's `settings.json` only
when the key is absent, so a value you set with `/memory` is kept. A managed
value could not be turned back on from `/memory`. It is the only key a start
writes to the home's settings. A start never replaces the home's `CLAUDE.md` or
`settings.json`, and never touches `.credentials.json`.

The ai-workspace plugin finds the workspace at `/workspace` in every role,
including `code`, which starts in `/src`. The entrypoint seeds its default
workspace in the home and leaves one you have set alone.

## Connecting over SMB

There is one Samba for the host, started by `./aiwr up` as its own Compose
project, with one share per stack and one login. The share is named after the
stack, so the address is `smb://<host>/<stack>`, and `./aiwr smb` prints each
one with the user and password. Adding or removing a stack changes the shares
on the next `./aiwr up`. Each share writes files as its own stack's uid, so a
file saved through `personal` is owned the same as one the agent wrote.

If you used the older single-server setup, the share path changes from
`workspace` to the stack's name.

The share is tuned for macOS and Linux clients. SMB3 is the floor and
encryption is required, which both handle natively. Only one process on the
host can bind port 445, so any other Samba must be stopped first.

### Choosing your own password

`./aiwr init` generates one into `secrets/smb_password`, or takes one you type.
To use your own later, edit that file:

```bash
$EDITOR secrets/smb_password
docker restart aiwr-samba   # or the SMB_PROJECT value in host.env
```

Restart the container rather than running `./aiwr up`. Compose does not
recreate a container when only a file secret's content changes, so `up` leaves
the old password working and refuses the new one.

Editing in place keeps the mode at 0600, and so does a shell redirect onto the
existing file. Creating the file from scratch would leave it 0644. Prefer an
editor over `echo mypassword > ...`, which puts the password in your shell
history. A trailing newline is fine, because the entrypoint reads the file with
a command substitution that strips it. A trailing space is not.

`./aiwr init` never overwrites a password that already exists. Samba rebuilds its
passdb from the file on every boot, which is why restarting the container
applies a change.

### Connecting

On macOS, connect with **⌘K → `smb://<host>/<stack>`**, using the Samba user
from `host.env`. The share will not appear in Finder's sidebar. That is
deliberate: NetBIOS is disabled and there is nothing to discover. Adding Avahi
would need host networking, which conflicts with publishing port 445
explicitly.

Do not disable SMB signing or encryption on the client to "fix" performance.

**Windows.** Nothing here blocks a Windows client. `vfs_fruit` only engages
when a client negotiates the Apple extensions, so it stays out of the way.
Two things in [samba/smb.conf.template](samba/smb.conf.template) are worth changing
if Windows is a first-class client: add `Thumbs.db` and `desktop.ini` to
`veto files`, and lower `server min protocol` if you need to support anything
older than Windows 8, which is where SMB3 and encryption arrived.

## Plugins

One setting per role, in its `role.env`, space separated. Empty means none, because which plugins a
role wants is a deployment's choice rather than this repo's.

```bash
CLAUDE_PLUGINS=superpowers@anthropics/claude-plugins-official ai-workspace@sebmartin/ai-workspace-plugin#release/3 /src/my-plugin
```

That gets long, and the file has no line continuation: a bare wrap or a trailing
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

Then `./aiwr up <stack> <role>` to recreate, and `./aiwr plugins <stack> <role>` to confirm what is live.

### A directory you are working in

A plugin being worked on is not in any marketplace, so the container generates
one, symlinking each path into it. The path needs a `.claude-plugin/plugin.json`,
and the `name` in it is the name the plugin is installed under.

**Reinstalled from disk on every start, so edits take effect on `./aiwr restart`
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

Drop it from the list and restart the role. Anything the container installed that is no
longer listed is uninstalled on the next start.

Anything you install by hand inside the container with `claude plugin` persists
in the role's mounted config directory, but it is not recorded anywhere, so prefer the
setting above for anything you would want back after a rebuild.

## Source code, for coding work

The `code` role works on source code in `/src`, which is `src/` under
`AIWR_ROOT` by default. Set `SRC_MOUNT` in `stacks/<stack>/stack.env` only if
your code lives somewhere else:

```bash
SRC_MOUNT=/srv/src
```

Either way it is not inside the workspace. That is what keeps it out of the
hourly snapshot and the SMB share, since both mount the workspace path
specifically rather than the root. It is also mounted only into `code`, so the
backup container and `chat` cannot see it at all.

The consequence is the thing to know: **`/src` is not backed up.** Nothing on
`BACKUP_MOUNT` covers it. Work that has not been pushed exists only on this
machine, and only until the disk does not. Push branches as you go.

### Working with GitHub

`gh` is in the image, from GitHub's own apt repo rather than Debian's, which
ships a version from early 2024. With a token the agent can clone, branch,
push and open pull requests from `/src`.

Each role has its own token file, `stacks/<stack>/secrets/github_token_<role>`.
`./aiwr init <stack>` asks for the `code` role's and always creates the file,
empty if you skip it. Compose mounts it into that role as a secret at
`/run/secrets/github_token`, and the entrypoint reads it into `GH_TOKEN` only
when it is not empty. `chat` has no such secret, so **the GitHub token never
reaches `chat`**: its log says there is no token, and public clones still work.
An empty file means that role has no GitHub access, which is a valid way to
run.

`gh` reads `GH_TOKEN` from the environment, and the entrypoint also logs `gh`
in with it so a shell opened with `./aiwr shell` is authenticated too. That
login lives in the container's own home, which is not persisted, and is redone
on every start. The image points git's credential helper at `gh`, so
`git push` uses the same token.

Use a fine-grained token limited to the repositories you want.
[This link](https://github.com/settings/personal-access-tokens/new?name=ai-workspace-remote&contents=write&pull_requests=write)
prefills the name and the two permissions it needs, `Contents: write` and
`Pull requests: write`, leaving you to pick the repositories. `./aiwr init`
prints it too.

**Those permissions also allow merging.** There is no token scope that grants
"open pull requests but never merge", because merging needs the same two
permissions as pushing a branch. If you want that guarantee, protect the
branch and require a review. Instructions to an agent are a convention, not
an enforcement.

The token is in the role's environment, so `./aiwr shell <stack> code` and then
`env` reveals it. It stays out of `docker inspect`, which is what the file
mount buys.

### Who commits

Git needs an author, and the container has none of its own, so a commit under
`/src` fails without this.

```bash
GIT_USER_NAME=Your Name
GIT_USER_EMAIL=you@example.com
```

`./aiwr init <stack>` fills both in from the git config of whoever runs it, so
there is normally nothing to set. A value already in `stack.env` is left alone.

They are written to the container's git config at startup rather than left in
the environment, so they also apply to a shell opened with `./aiwr shell`.

### How Claude knows about it

The `code` role starts in `/src`, but dev-work writes into threads in
`/workspace`. Claude confines its file tools to the working directory, so
`code`'s `settings.json` lists `/workspace` in
`permissions.additionalDirectories`. As a managed setting it applies to every
session, including the ones remote-control spawns, which is why it is a
setting rather than `--add-dir` on the command line.

Nothing otherwise says what the directory is for, and an agent working in
`/workspace` has no reason to guess, so `./aiwr init <stack>` also writes a
starter `CLAUDE.md` at the root of the source directory. **It only does this
when there is no `CLAUDE.md` there.** One that already exists explains how you
actually use the directory, so it wins and is never touched.

## The device name in claude.ai

The device name is the **container hostname**. Claude Code sends
`os.hostname()` as `machine_name` when it registers, and no environment
variable or config key overrides it. Leave the hostname unset and you get
Docker's generated container ID, which is where a bare hex string comes from.

Each role's `compose.yml` sets it to `<stack>-<role>`, so `personal-chat` and
`personal-code` appear, and two stacks are never confused. Hostname is fixed
when the container is created, so changing it needs a recreate
(`./aiwr up <stack> <role>`), not a restart.

Auto-generated *session* names inside that device get the hostname as a
prefix too, which falls out of the same setting.

## Session survival across restarts

`./aiwr restart <stack> <role>` brings back the sessions the previous server
was serving, for roughly four hours after it stopped. Three things make that
work, and all three are easy to break:

- **The working directory is fixed per role.** Transcripts are stored under a
  directory keyed on the working directory with `/` replaced by `-`, so `chat`,
  which starts in `/workspace`, uses `-workspace`, and `code` uses `-src`. It is
  set in the role's `compose.yml` and not offered as a setting, because
  changing it would orphan every existing session.
- **`~/.claude` and `~/.claude.json` are persisted.** Transcripts,
  credentials and plugin state live in the first, onboarding and trust in the
  second. `~/.local` is not persisted, so a recreate reverts Claude to the
  image's version.
- **`init: true` plus `exec`.** Without tini, `claude` is PID 1 and discards
  SIGTERM, so every stop waits out the grace period and then SIGKILLs
  mid-transcript.

The entrypoint never passes `--no-create-session-in-dir`, which would forfeit
the re-serve behaviour, and leaves `--name` unset by default for the same
reason.

Check what is on disk with:

```bash
./aiwr shell personal chat
ls /config/projects/-workspace/
```

Use `./aiwr shell`, never `docker attach`. Attaching to a `tty: true`
container running the remote-control server drops you into its stdio, and a
stray Ctrl+C stops the server and kills live sessions.

### Where Claude's state lives

`CLAUDE_CONFIG_DIR=/config`, backed by one directory bind mount of
`$AIWR_ROOT/homes/<role>`. That puts `settings.json`, `plugins/` and
`.claude.json` together, so everything Claude records persists, and each role
has its own login and sessions.

The home itself is deliberately not mounted. Mounting it would hide
`/home/claude/.local`, where Claude and `uv` are installed. Mounting the two
config paths individually does not work either, because `.claude.json` is
rewritten by rename and a single-file bind mount cannot be replaced, so
anything written there is lost. A recreate still reverts Claude to the version
in the image, since `~/.local` is not persisted. `./aiwr build` moves that
version forward.

## Backup and restore

Each stack has its own backup container and target. Three jobs, run by
supercronic inside it as the stack's uid, so nothing it writes is root-owned.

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
into it: they are append-only JSONL that grow steadily, and committing them
every cycle would store a fresh full blob of a growing file each time.

**The rsync filter is an allowlist ending in `--exclude='*'`.** An exclude
list would be correct only for the files that exist today and would silently
start copying anything a future release adds to `~/.claude`. Copied:
`projects/`, `todos/`, `file-history/`, `history.jsonl`, and the two small
plugin manifests. Everything else is excluded by default, including
`.credentials.json`, `settings.json` (which can carry an `env` block with API
keys) and the plugin cache.

Each role is guarded and mirrored on its own, to `claude-home/<role>/` on
`BACKUP_MOUNT`. A role whose dry run trips the guard is skipped and the others
carry on, and the job fails if any role failed. **A mirror already at the top
level of `claude-home/` from before roles is left where it is.** Nothing reads
or removes it, so copy from it by hand if you need it.

No environment variable widens that set. The paths are hardcoded in the
script, the homes are mounted read-only, and before every real run a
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

Transcripts are in `claude-home/<role>/` beside the repository. Copy each into
`$AIWR_ROOT/homes/<role>`.

Do this once before relying on it.

## Operations

```bash
./aiwr ps                     # container status, every stack, plus the backup's health
./aiwr logs personal chat     # follow one role
./aiwr restart personal       # restart the roles, which is the whole update ritual
./aiwr plugins personal code  # which plugins and versions are live
./aiwr init personal          # set up, or re-check, everything the stack describes
./aiwr backup-now personal    # force a snapshot and a transcript copy
./aiwr build                  # refresh base images and apt packages
./aiwr check                  # validate the Compose and Samba configs, shellcheck, tests
```

`./aiwr restart` picks up a new Claude version, because Claude auto-updates in
the background on the stable channel and the new version takes effect on next
process start. Base images, apt packages and `uv` are not covered by that. Run
`./aiwr build` occasionally, then `./aiwr up`.

### After pulling a new version

Run `./aiwr init <stack>` for each stack before `./aiwr up`. It is idempotent,
and it is what creates anything a new version expects that your existing tree
does not have. Changes to a role template do not reach roles already copied, so
compare them by hand.

## Moving the old single-server setup to a personal stack

This is the deploy. It is run by hand on the Docker host, and the old setup
stays as it is so you can go back at any point. The new stack takes its
settings from the old one and nothing else. Replace `/srv/ai-workspace` below
with your own paths.

1. In the old setup's checkout, run the commit and transcript jobs once, and
   note its `AIWR_ROOT`, `BACKUP_MOUNT`, `SRC_MOUNT`, `WORKSPACE_UID` and
   `WORKSPACE_GID`.
2. Clone this repository fresh in a new directory, outside `SRC_MOUNT`, and
   leave the old checkout untouched. Check that the old checkout is not inside
   `SRC_MOUNT` either, since `code` could otherwise read its `secrets/`.
3. In the old checkout, stop the old setup with `docker compose down`, which
   frees port 445.
4. In the new clone, run `./aiwr init` and choose the Samba user. To keep the
   Mac's saved password, put the old one in `secrets/smb_password` first.
5. Run `./aiwr init personal` with these answers:
   - a new root, such as `/srv/ai-workspace/personal`;
   - the old setup's workspace as `WORKSPACE_PATH`;
   - the old `BACKUP_MOUNT` and `SRC_MOUNT`;
   - the old uid and gid;
   - the GitHub token for `code`.
6. Run `./aiwr login personal chat` and `./aiwr login personal code`.
7. Optionally, bring the old server's sessions into `chat`, with the snippet
   below, before the first `up`.
8. Run `./aiwr up personal`. Both roles, the backup and Samba are running.
   `code`'s log says GitHub is authenticated and dev-work is installed, and
   `chat`'s log says there is no token.
9. In claude.ai, `personal-chat` and `personal-code` appear. If one says Remote
   Control isn't enabled for the account, log that home out and in again.
10. In a `personal-code` session, turn on dynamic workflows in `/config`.
11. On the Mac, connect to `smb://<host>/personal` with the new user.
12. Run `./aiwr backup-now personal`. It reports a commit, one mirrored role
    per role, and no guard trip.
13. To go back at any point: `./aiwr down` in the new clone, then
    `docker compose up -d` in the old checkout.

Once you are sure, rename the old copy rather than deleting it, and leave it a
week.

### Importing the old sessions

Transcripts are keyed by working directory, and `chat` keeps `/workspace`, so
the old server's sessions show up in `/resume` once they are in `homes/chat`.
This is a one-shot copy, not an `aiwr` command. It runs as the stack's uid, with
the transcript backup's allowlist, so credentials and settings stay behind, and
it refuses if `chat` already has sessions. Set the four variables first.

```bash
OLD_HOME=/srv/old-setup/home            # the old setup's $AIWR_ROOT/home
NEW_ROOT=/srv/ai-workspace/personal     # the stack's AIWR_ROOT
STACK_UID=1000                          # the stack's WORKSPACE_UID
STACK_GID=1000                          # the stack's WORKSPACE_GID

as_stack() { sudo setpriv --reuid="$STACK_UID" --regid="$STACK_GID" --clear-groups "$@"; }

# A refused sudo or an unreadable home must not look like a chat with no
# sessions, so the first check is that the home can be read at all.
if ! as_stack test -d "$NEW_ROOT/homes/chat"; then
  echo "cannot read $NEW_ROOT/homes/chat as uid $STACK_UID. Not copying." >&2
elif as_stack test -d "$NEW_ROOT/homes/chat/projects" &&
     [ -n "$(as_stack ls -A "$NEW_ROOT/homes/chat/projects")" ]; then
  echo "homes/chat/projects is not empty, so chat already has sessions. Not copying." >&2
else
  as_stack rsync -a \
    --include='projects/'       --include='projects/**' \
    --include='todos/'          --include='todos/**' \
    --include='file-history/'   --include='file-history/**' \
    --include='history.jsonl' \
    --exclude='*' \
    "$OLD_HOME/" "$NEW_ROOT/homes/chat/"
fi
```

The old home must be readable by the stack's uid, which it is when `personal`
keeps the old uid. Run it before the first `./aiwr up`, so nothing is writing to
`homes/chat` while it copies.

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

**`/src` is not backed up.** It is outside the workspace, and the backup
container mounts the workspace rather than the root, so nothing there reaches
it. Pointing the existing mechanism at it would not work either: that is a git
journal, and source repositories carry their own nested `.git`, which a
containing repository cannot track. Backing them up needs a different one, and it has not been built, so
unpushed work under `/src` has no copy anywhere. It also has a question
attached: a source tree holds `.env` files and other credentials, and
`BACKUP_MOUNT` is append-only, so anything written there cannot be retracted.

**`secrets/` and `stacks/*/secrets/` are the security perimeter.** They hold the
SMB password and, if you set one, a GitHub token that can push and open pull
requests. They are gitignored along with `stacks/` and `host.env`, and no
container has them mounted apart from its own secret.

## Troubleshooting

| symptom | cause |
|---|---|
| Device shows as a hex ID in claude.ai | the role's `compose.yml` has no `hostname`, or the container was restarted rather than recreated |
| Container up, nothing in claude.ai | blocked on a prompt. `docker attach <stack>-<role>` to see it, answer, detach with Ctrl+P Ctrl+Q, not Ctrl+C |
| Sessions do not come back after a restart | more than ~4h elapsed |
| `./aiwr plugins` shows `enabled: false` | the same plugin name is installed from two marketplaces |
| Stop takes the full grace period | SIGTERM is not reaching claude, check `init: true` |
| Share not visible in Finder | expected, connect with ⌘K, there is no discovery |
| An old bookmark to `smb://<host>/workspace` fails | shares are named after the stack now, use `smb://<host>/<stack>` |
| Backup container unhealthy | read `WARNINGS.md` in the workspace, which says which job failed and why |
| A role restarting in a loop on first run | no credentials yet. Run `./aiwr login <stack> <role>`, which does not need the stack up |
| `dest_missing` in the logs | `BACKUP_MOUNT` has no `.aiwr-backup` marker, so the storage is not mounted. Mount it, then `./aiwr init <stack>` |
| `cannot lock ref 'refs/heads/backup'` | a stale `.lock` in `$BACKUP_MOUNT/workspace.git` after an interrupted push. Delete it |
| `guard_tripped` in the logs | the transcript filter would have sent credential material for that role, so nothing was transferred for it |
| `aiwr cannot act as uid` | `sudo` or `setpriv` is missing or refused. Install them, or set `WORKSPACE_UID` to your own uid |

## License

MIT. See [LICENSE](LICENSE).
