"""Command-line interface for Git SSH Manager.

The CLI is organized as subcommands, plus a default interactive mode when
invoked with no arguments. Output uses ANSI color when stdout is a TTY.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import activator, git_ops
from .accounts import Account, AccountStore
from .detector import detect_accounts


# ---------------------------------------------------------------------- styling

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _wrap(code: str, text: str) -> str:
    if not _COLOR:
        return text
    return f"\x1b[{code}m{text}\x1b[0m"


def bold(s: str) -> str:
    return _wrap("1", s)


def green(s: str) -> str:
    return _wrap("32", s)


def yellow(s: str) -> str:
    return _wrap("33", s)


def red(s: str) -> str:
    return _wrap("31", s)


def dim(s: str) -> str:
    return _wrap("2", s)


def cyan(s: str) -> str:
    return _wrap("36", s)


# ---------------------------------------------------------------------- helpers


def _shorten(p: str) -> str:
    home = str(Path.home())
    if p.startswith(home):
        return "~" + p[len(home):]
    return p


def _resolve_account(store: AccountStore, identifier: str) -> Account:
    """Look up an account by id, exact name, or unique substring (case-insensitive)."""
    if not identifier:
        raise SystemExit("error: account identifier is required")

    by_id = store.get(identifier)
    if by_id is not None:
        return by_id

    needle = identifier.lower()
    exact = [a for a in store.accounts if a.name.lower() == needle]
    if len(exact) == 1:
        return exact[0]

    matches = [a for a in store.accounts if needle in a.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) == 0:
        raise SystemExit(f"error: no account matches '{identifier}'.")
    names = ", ".join(repr(a.name) for a in matches)
    raise SystemExit(f"error: '{identifier}' is ambiguous. Matches: {names}")


def _resolve_repo(args: argparse.Namespace) -> Path:
    if getattr(args, "here", False):
        return Path.cwd()
    if getattr(args, "repo", None):
        return Path(args.repo).expanduser()
    raise SystemExit("error: pass --repo PATH or --here")


def _prompt(label: str, default: str = "", required: bool = True) -> str:
    """Prompt the user for a line of input."""
    suffix = f" [{default}]" if default else ""
    while True:
        try:
            value = input(f"{label}{suffix}: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            raise SystemExit(130)
        if not value and default:
            return default
        if value or not required:
            return value
        print(red("  required"))


def _confirm(question: str, default_yes: bool = False) -> bool:
    suffix = "[Y/n]" if default_yes else "[y/N]"
    try:
        ans = input(f"{question} {suffix} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not ans:
        return default_yes
    return ans in ("y", "yes")


# ---------------------------------------------------------------------- rendering


def _render_account_row(idx: int | None, a: Account, active_key: str | None) -> str:
    is_active = (
        active_key is not None
        and Path(a.ssh_key_path).expanduser() == Path(active_key).expanduser()
    )
    marker = green("●") if is_active else dim("○")
    name = bold(a.name) if is_active else a.name
    idx_str = f"{idx:>2}. " if idx is not None else "    "
    email = a.git_user_email or dim("(no email set)")
    return (
        f"{idx_str}{marker} {name}\n"
        f"      {dim('email :')} {email}\n"
        f"      {dim('key   :')} {_shorten(a.ssh_key_path)}\n"
        f"      {dim('host  :')} {a.ssh_host_alias}"
    )


def _print_account_list(store: AccountStore, numbered: bool = False) -> None:
    if not store.accounts:
        print(yellow("No accounts configured yet."))
        print(f"Run {bold('gsm detect')} to auto-discover, or {bold('gsm add')} to add one.")
        return
    active_key = activator.current_global_identity_file()
    print()
    for i, a in enumerate(store.accounts, start=1):
        print(_render_account_row(i if numbered else None, a, active_key))
        print()


# ---------------------------------------------------------------------- commands


def cmd_list(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    _print_account_list(store, numbered=False)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    active_key = activator.current_global_identity_file()
    try:
        gi = git_ops.get_global_identity()
    except git_ops.GitError as e:
        print(red(str(e)))
        return 1

    print(bold("Global identity"))
    print(f"  user.name        : {gi.user_name or dim('(unset)')}")
    print(f"  user.email       : {gi.user_email or dim('(unset)')}")
    print(
        f"  github.com key   : "
        f"{_shorten(active_key) if active_key else dim('(no Host github.com block in ~/.ssh/config)')}"
    )

    matched = store.find_by_key(active_key) if active_key else None
    if matched:
        print(f"  matched account  : {green(matched.name)}")
    elif active_key:
        print(f"  matched account  : {yellow('(key not registered with gsm)')}")

    cwd = Path.cwd()
    if git_ops.is_git_repo(cwd):
        try:
            root = git_ops.repo_root(cwd)
            li = git_ops.get_local_identity(root)
        except git_ops.GitError as e:
            print(red(f"\nlocal repo lookup failed: {e}"))
            return 0
        print()
        print(bold(f"Local identity ({_shorten(str(root))})"))
        print(f"  user.name        : {li.user_name or dim('(inherits global)')}")
        print(f"  user.email       : {li.user_email or dim('(inherits global)')}")
        print(f"  core.sshCommand  : {li.ssh_command or dim('(inherits global)')}")
    else:
        print()
        print(dim("(not inside a git repo — run from one to see local identity)"))
    return 0


def cmd_detect(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    found = detect_accounts()
    if not found:
        print(yellow("No GitHub accounts detected in ~/.ssh/."))
        return 0

    new_items: list[tuple[Account, str]] = []  # (account, source)
    skipped = 0
    for d in found:
        if store.find_by_key(d.ssh_key_path):
            skipped += 1
            continue
        new_items.append(
            (
                Account(
                    name=d.suggested_name,
                    git_user_name=d.suggested_name,
                    git_user_email=d.git_email_guess or "",
                    ssh_key_path=d.ssh_key_path,
                    ssh_host_alias=d.ssh_host_alias or "github.com",
                ),
                d.source,
            )
        )

    if not new_items:
        print(green(f"All {skipped} detected account(s) already known. Nothing to add."))
        return 0

    print(bold(f"Detected {len(new_items)} new account(s):"))
    print()
    for a, source in new_items:
        print(f"  {bold(a.name)}  {dim(f'[{source}]')}")
        print(f"    email : {a.git_user_email or dim('(needs editing)')}")
        print(f"    key   : {_shorten(a.ssh_key_path)}")
        print(f"    host  : {a.ssh_host_alias}")
        print()

    if not args.yes and not _confirm("Save these accounts?", default_yes=True):
        print(dim("aborted; nothing saved."))
        return 0

    for a, _ in new_items:
        store.add(a)
    store.save()
    print(green(f"saved {len(new_items)} account(s) to ~/.git-ssh-manager/accounts.json"))
    print(
        dim(
            f"({skipped} already known)"
            if skipped
            else "(tip: edit any account whose email is blank)"
        )
    )
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    print(bold("Add a new account."))
    name = _prompt("Display name (e.g. Personal)")
    git_name = _prompt("Git user.name", default=name)
    git_email = _prompt("Git user.email")
    if "@" not in git_email:
        print(red("error: email must contain '@'"))
        return 1
    key_path = _prompt("SSH private key path", default="~/.ssh/id_ed25519")
    expanded = Path(key_path).expanduser()
    if not expanded.exists():
        print(red(f"error: key not found: {expanded}"))
        return 1
    host_alias = _prompt("SSH host alias", default="github.com")

    account = Account(
        name=name,
        git_user_name=git_name,
        git_user_email=git_email,
        ssh_key_path=key_path,
        ssh_host_alias=host_alias,
    )
    store.add(account)
    store.save()
    print(green(f"added '{account.name}'."))
    return 0


def cmd_edit(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    account = _resolve_account(store, args.account)
    print(bold(f"Editing '{account.name}'. Press Enter to keep current value."))

    name = _prompt("Display name", default=account.name)
    git_name = _prompt("Git user.name", default=account.git_user_name)
    git_email = _prompt("Git user.email", default=account.git_user_email)
    if "@" not in git_email:
        print(red("error: email must contain '@'"))
        return 1
    key_path = _prompt("SSH private key path", default=account.ssh_key_path)
    expanded = Path(key_path).expanduser()
    if not expanded.exists():
        print(red(f"error: key not found: {expanded}"))
        return 1
    host_alias = _prompt("SSH host alias", default=account.ssh_host_alias)

    updated = Account(
        id=account.id,
        name=name,
        git_user_name=git_name,
        git_user_email=git_email,
        ssh_key_path=key_path,
        ssh_host_alias=host_alias,
    )
    store.update(updated)
    store.save()
    print(green(f"updated '{updated.name}'."))
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    account = _resolve_account(store, args.account)
    if not args.yes and not _confirm(
        f"Remove '{account.name}' from gsm? (SSH keys and ~/.ssh/config are not touched.)",
        default_yes=False,
    ):
        print(dim("aborted."))
        return 0
    store.remove(account.id)
    store.save()
    print(green(f"removed '{account.name}'."))
    return 0


def cmd_use(args: argparse.Namespace) -> int:
    store = AccountStore.load()
    account = _resolve_account(store, args.account)

    if not Path(account.ssh_key_path).expanduser().exists():
        print(red(f"error: SSH key not found for '{account.name}': {account.ssh_key_path}"))
        return 1

    if args.here or args.repo:
        repo_path = _resolve_repo(args)
        if not git_ops.is_git_repo(repo_path):
            print(red(f"error: not a git repository: {repo_path}"))
            return 1
        if not args.yes:
            print(
                f"Set local git identity in {bold(_shorten(str(repo_path)))} to "
                f"{bold(account.name)} <{account.git_user_email}>?"
            )
            if not _confirm("Proceed?", default_yes=True):
                print(dim("aborted."))
                return 0
        try:
            result = activator.activate_for_repo(account, repo_path)
        except Exception as e:
            print(red(f"activation failed: {e}"))
            return 1
        print(green("ok."))
        print(result.summary)
        return 0

    if not args.yes:
        print(
            "Switch global identity to "
            f"{bold(account.name)} <{account.git_user_email}>?\n"
            "  • ~/.ssh/config will be updated (a backup is saved)\n"
            "  • git config --global user.name / user.email will be set"
        )
        if not _confirm("Proceed?", default_yes=True):
            print(dim("aborted."))
            return 0
    try:
        result = activator.activate_global(account)
    except Exception as e:
        print(red(f"activation failed: {e}"))
        return 1
    print(green("ok."))
    print(result.summary)
    if result.backup_path:
        print(dim(f"backup: {result.backup_path}"))
    return 0


def cmd_clear_repo(args: argparse.Namespace) -> int:
    repo_path = _resolve_repo(args)
    if not git_ops.is_git_repo(repo_path):
        print(red(f"error: not a git repository: {repo_path}"))
        return 1
    root = git_ops.repo_root(repo_path)
    if not args.yes and not _confirm(
        f"Clear local git identity in {_shorten(str(root))}?", default_yes=True
    ):
        print(dim("aborted."))
        return 0
    git_ops.clear_local_identity(root)
    print(green(f"cleared local user.name, user.email, core.sshCommand in {root}"))
    return 0


def cmd_interactive(args: argparse.Namespace) -> int:
    """Default mode: list accounts, prompt for selection, then choose scope."""
    store = AccountStore.load()
    if not store.accounts:
        print(yellow("No accounts configured yet."))
        if _confirm("Run auto-detect now?", default_yes=True):
            ns = argparse.Namespace(yes=False)
            cmd_detect(ns)
            store = AccountStore.load()
        if not store.accounts:
            return 0

    _print_account_list(store, numbered=True)

    try:
        raw = input(f"Pick account by number (1-{len(store.accounts)}), or q to quit: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return 130
    if raw.lower() in ("q", "quit", "exit", ""):
        return 0
    if not raw.isdigit() or not (1 <= int(raw) <= len(store.accounts)):
        print(red("invalid selection."))
        return 1
    account = store.accounts[int(raw) - 1]

    cwd = Path.cwd()
    in_repo = git_ops.is_git_repo(cwd)
    print()
    print("Where do you want to apply this?")
    print(f"  {bold('1')}) Globally  (~/.ssh/config + git --global)")
    if in_repo:
        print(f"  {bold('2')}) This repo only  ({_shorten(str(cwd))})")
    print(f"  {bold('q')}) Cancel")
    try:
        scope = input("> ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return 130

    if scope in ("q", "quit", ""):
        print(dim("cancelled."))
        return 0
    if scope == "1":
        ns = argparse.Namespace(account=account.id, here=False, repo=None, yes=False)
        return cmd_use(ns)
    if scope == "2" and in_repo:
        ns = argparse.Namespace(account=account.id, here=True, repo=None, yes=False)
        return cmd_use(ns)
    print(red("invalid selection."))
    return 1


# ---------------------------------------------------------------------- parser


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gsm",
        description="Git SSH Manager — switch between GitHub identities on macOS.",
    )
    sub = p.add_subparsers(dest="command")

    sp = sub.add_parser("list", aliases=["ls"], help="List configured accounts.")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("status", help="Show currently active identity (global + cwd repo).")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("detect", help="Auto-detect GitHub accounts from ~/.ssh.")
    sp.add_argument("-y", "--yes", action="store_true", help="Save without prompting.")
    sp.set_defaults(func=cmd_detect)

    sp = sub.add_parser("add", help="Add a new account interactively.")
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("edit", help="Edit an existing account.")
    sp.add_argument("account", help="Account name, id, or unique substring.")
    sp.set_defaults(func=cmd_edit)

    sp = sub.add_parser("remove", aliases=["rm"], help="Remove an account.")
    sp.add_argument("account", help="Account name, id, or unique substring.")
    sp.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    sp.set_defaults(func=cmd_remove)

    sp = sub.add_parser("use", help="Activate an account (global by default).")
    sp.add_argument("account", help="Account name, id, or unique substring.")
    scope = sp.add_mutually_exclusive_group()
    scope.add_argument("--here", action="store_true", help="Apply to the current repo only.")
    scope.add_argument("--repo", metavar="PATH", help="Apply to the specified repo only.")
    sp.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    sp.set_defaults(func=cmd_use)

    sp = sub.add_parser(
        "clear-repo",
        help="Clear local user.name/email/core.sshCommand from a repo.",
    )
    scope = sp.add_mutually_exclusive_group(required=True)
    scope.add_argument("--here", action="store_true", help="Operate on the current repo.")
    scope.add_argument("--repo", metavar="PATH", help="Operate on the specified repo.")
    sp.add_argument("-y", "--yes", action="store_true", help="Skip confirmation.")
    sp.set_defaults(func=cmd_clear_repo)

    return p


def main(argv: list[str] | None = None) -> int:
    if shutil.which("git") is None:
        print(red("error: 'git' not found on PATH."), file=sys.stderr)
        return 127

    parser = _build_parser()
    if argv is None:
        argv = sys.argv[1:]

    if not argv:
        return cmd_interactive(argparse.Namespace())

    args = parser.parse_args(argv)
    func: Callable[[argparse.Namespace], int] | None = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 0
    try:
        return func(args)
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
