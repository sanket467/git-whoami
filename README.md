# gsm — Git SSH Manager

A small CLI for macOS to manage multiple GitHub SSH keys / accounts and quickly
switch which one is used for `git` commits and pushes — globally or per-repo.

Built because juggling personal and work GitHub accounts on the same machine
inevitably leads to commits made under the wrong identity.

## What it does

- **Auto-detects** GitHub accounts on your Mac by:
  - Parsing `~/.ssh/config` for `Host` entries that point to `github.com`
  - Scanning `~/.ssh/` for private keys (matched with their `.pub` files)
- Lets you **add accounts manually** for anything it missed
- **Activates** an account in one command, which:
  - **Globally**: rewrites the `Host github.com` block in `~/.ssh/config` to use
    the chosen `IdentityFile`, and sets `git config --global user.name` /
    `user.email`
  - **Per-Repo**: sets `core.sshCommand`, `user.name`, and `user.email` in the
    selected repo's local `.git/config` — leaves global config untouched
- Shows the **currently active** account at a glance via `gsm status`

## Requirements

- macOS or Linux (paths are POSIX)
- Python 3.9+ (any flavor — system Python, pyenv, Homebrew, etc. No Tk needed.)
- `git` and `ssh` on `PATH`

No third-party Python packages required.

## Install

Clone this repo, then either:

**Option A — run from the repo directory:**

```bash
./gsm-cli <command>
```

**Option B — symlink into your `PATH` so you can just type `gsm`:**

```bash
ln -s "$(pwd)/gsm-cli" /usr/local/bin/gsm
# or, if /usr/local/bin needs sudo on your machine:
ln -s "$(pwd)/gsm-cli" ~/.local/bin/gsm   # ensure ~/.local/bin is on PATH
```

After that, `gsm` works from any directory. The rest of this README assumes you
installed it as `gsm`.

## First run

```bash
gsm detect       # scans ~/.ssh and adds anything it finds
gsm list         # shows all known accounts; the active one has a green ●
gsm status       # shows global identity + current repo's identity
```

`gsm detect` will pick up any private key with a sibling `.pub` file. The email
is read from the `.pub` file's comment when present. Display names are guessed
from the file/host name; clean them up with `gsm edit <name>`.

## Commands

```
gsm                       Interactive picker: list accounts, pick one, choose scope
gsm list                  List all accounts (active marked with ●)
gsm status                Show global + current-repo identity
gsm detect [-y]           Auto-detect accounts from ~/.ssh
gsm add                   Interactively add an account
gsm edit <name>           Edit an account
gsm remove <name> [-y]    Delete an account from gsm

gsm use <name>            Activate globally  (rewrites ~/.ssh/config + git --global)
gsm use <name> --here     Activate for the current repo only
gsm use <name> --repo P   Activate for the repo at path P
                          add -y to skip the confirmation prompt

gsm clear-repo --here     Unset local user.name/email/core.sshCommand
gsm clear-repo --repo P
```

`<name>` accepts the account's display name (case-insensitive, exact or unique
substring) or its internal id.

## Examples

```bash
# Bootstrap
$ gsm detect -y

# See where you are
$ gsm status

# Switch your default GitHub identity to "Personal"
$ gsm use personal

# In a work repo, force the work identity locally without touching globals
$ cd ~/code/work-thing
$ gsm use work --here

# Or, on the fly
$ gsm use work --repo ~/code/work-thing -y

# Undo a per-repo override
$ cd ~/code/work-thing
$ gsm clear-repo --here
```

## How global switching works

Your `~/.ssh/config` is expected to have (or will be created with) a block:

```
Host github.com
    HostName github.com
    User git
    IdentityFile ~/.ssh/<chosen key>
    IdentitiesOnly yes
```

When you `gsm use <name>` (without `--here`/`--repo`), only the `IdentityFile`
line in that block is rewritten in place. Other Host blocks, comments, and
unrelated directives are preserved. A timestamped backup of the previous
`~/.ssh/config` is written to `~/.git-ssh-manager/backups/` before each change.

Then it runs:

```bash
git config --global user.name  "<name>"
git config --global user.email "<email>"
```

## How per-repo switching works

For a chosen repo `gsm use <name> --here` runs:

```bash
git config --local user.name        "<name>"
git config --local user.email       "<email>"
git config --local core.sshCommand  "ssh -i <key> -o IdentitiesOnly=yes"
```

This overrides global settings for that repo only — no remote URL rewriting,
no host aliases needed.

## Where data lives

- `~/.git-ssh-manager/accounts.json` — your saved accounts
- `~/.git-ssh-manager/backups/` — timestamped backups of `~/.ssh/config`,
  one per modification
- `~/.ssh/config` — modified only by `gsm use <name>` (no `--here`/`--repo`)

## Caveats

- "Detection" of which GitHub account a key belongs to is best-effort. The
  email is taken from the `.pub` file's trailing comment when it looks like an
  email; otherwise the field is left blank. You can always fix it with
  `gsm edit`.
- The app only modifies the `Host github.com` block in `~/.ssh/config`. If you
  use Host aliases like `github.com-personal` for cloning, those are left as-is.
- Removing an account with `gsm remove` only forgets it from gsm — it does not
  touch `~/.ssh/config` or the key files on disk.

## Project layout

```
git-ssh-manager/
├── gsm-cli                # bash launcher (symlink this to ~/bin/gsm)
├── README.md
├── requirements.txt       # (no third-party deps)
└── gsm/
    ├── __main__.py        # python -m gsm entry
    ├── cli.py             # argparse subcommands + interactive picker
    ├── ssh_config.py      # parser/writer for ~/.ssh/config
    ├── detector.py        # scans ssh_config + ~/.ssh for GitHub accounts
    ├── accounts.py        # Account model + JSON storage
    ├── git_ops.py         # git config wrappers (global + per-repo)
    └── activator.py       # ties SSH config + git config together
```
