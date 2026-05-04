"""High-level "activate this account" operations.

Keeps the UI thin by exposing two entry points:

- :func:`activate_global` — rewrite the ``Host github.com`` block in
  ``~/.ssh/config`` to use the account's key, plus ``git config --global``
  for the user identity.
- :func:`activate_for_repo` — set ``user.name``, ``user.email``, and
  ``core.sshCommand`` in a repo's local config. Leaves global config alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import git_ops
from .accounts import Account, BACKUP_DIR
from .ssh_config import SSHConfig, expand_path


@dataclass
class ActivationResult:
    summary: str
    backup_path: Path | None = None


def activate_global(account: Account) -> ActivationResult:
    """Make ``account`` the default identity for ``git@github.com``."""
    cfg = SSHConfig.load()
    block = cfg.upsert_host("github.com")
    if not block.get("HostName"):
        block.set("HostName", "github.com")
    if not block.get("User"):
        block.set("User", "git")
    block.set("IdentityFile", _normalize_for_ssh_config(account.ssh_key_path))
    block.set("IdentitiesOnly", "yes")

    backup = cfg.save(backup_dir=BACKUP_DIR)

    git_ops.set_global_identity(account.git_user_name, account.git_user_email)

    return ActivationResult(
        summary=(
            f"Global identity is now '{account.name}'.\n"
            f"  user.name  = {account.git_user_name}\n"
            f"  user.email = {account.git_user_email}\n"
            f"  IdentityFile (github.com) = {account.ssh_key_path}"
        ),
        backup_path=backup,
    )


def activate_for_repo(account: Account, repo_path: Path) -> ActivationResult:
    """Set the account as the local identity for a single git repo."""
    if not git_ops.is_git_repo(repo_path):
        raise ValueError(f"Not a git repository: {repo_path}")
    root = git_ops.repo_root(repo_path)
    git_ops.set_local_identity(
        root,
        name=account.git_user_name,
        email=account.git_user_email,
        ssh_key_path=account.ssh_key_path,
    )
    return ActivationResult(
        summary=(
            f"Repo '{root}' will now use '{account.name}'.\n"
            f"  user.name        = {account.git_user_name}\n"
            f"  user.email       = {account.git_user_email}\n"
            f"  core.sshCommand  = {git_ops.build_ssh_command(account.ssh_key_path)}"
        ),
    )


def current_global_identity_file() -> str | None:
    """Return the IdentityFile currently set on ``Host github.com``, if any."""
    cfg = SSHConfig.load()
    block = cfg.find_host("github.com")
    if block is None:
        return None
    val = block.get("IdentityFile")
    return expand_path(val) if val else None


def _normalize_for_ssh_config(path: str) -> str:
    """Convert absolute paths inside $HOME back to ``~/...`` form."""
    p = Path(path).expanduser()
    home = Path.home()
    try:
        rel = p.relative_to(home)
        return f"~/{rel}"
    except ValueError:
        return str(p)
