"""Wrappers around ``git config`` for global and per-repo identity switching.

We deliberately shell out to ``git`` rather than parsing config files
ourselves. ``git`` is the source of truth for include directives, conditional
includes, etc., and shelling out costs us nothing for a desktop app.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path


class GitError(RuntimeError):
    pass


def _run(args: list[str], cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as e:
        raise GitError(f"git not found on PATH: {e}") from e
    if result.returncode != 0 and result.returncode != 1:
        # `git config --get` of a missing key returns 1, which is fine.
        raise GitError(
            f"git command failed ({' '.join(shlex.quote(a) for a in args)}):"
            f"\n{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def is_git_repo(path: Path) -> bool:
    if not path.exists() or not path.is_dir():
        return False
    try:
        out = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return False
    return out.returncode == 0 and out.stdout.strip() == "true"


def repo_root(path: Path) -> Path:
    out = _run(["git", "-C", str(path), "rev-parse", "--show-toplevel"])
    return Path(out)


@dataclass
class GitIdentity:
    user_name: str | None
    user_email: str | None
    ssh_command: str | None


def get_global_identity() -> GitIdentity:
    return GitIdentity(
        user_name=_get_global("user.name"),
        user_email=_get_global("user.email"),
        ssh_command=_get_global("core.sshCommand"),
    )


def get_local_identity(repo_path: Path) -> GitIdentity:
    return GitIdentity(
        user_name=_get_local(repo_path, "user.name"),
        user_email=_get_local(repo_path, "user.email"),
        ssh_command=_get_local(repo_path, "core.sshCommand"),
    )


def set_global_identity(name: str, email: str) -> None:
    _set_global("user.name", name)
    _set_global("user.email", email)


def set_local_identity(repo_path: Path, name: str, email: str, ssh_key_path: str) -> None:
    _set_local(repo_path, "user.name", name)
    _set_local(repo_path, "user.email", email)
    ssh_cmd = build_ssh_command(ssh_key_path)
    _set_local(repo_path, "core.sshCommand", ssh_cmd)


def clear_local_identity(repo_path: Path) -> None:
    for key in ("user.name", "user.email", "core.sshCommand"):
        try:
            _run(["git", "-C", str(repo_path), "config", "--local", "--unset", key])
        except GitError:
            pass


def build_ssh_command(ssh_key_path: str) -> str:
    """Construct a ``core.sshCommand`` value that forces a specific identity."""
    expanded = str(Path(ssh_key_path).expanduser())
    quoted = shlex.quote(expanded)
    return f"ssh -i {quoted} -o IdentitiesOnly=yes"


def _get_global(key: str) -> str | None:
    out = _run(["git", "config", "--global", "--get", key])
    return out or None


def _set_global(key: str, value: str) -> None:
    _run(["git", "config", "--global", key, value])


def _get_local(repo_path: Path, key: str) -> str | None:
    out = _run(["git", "-C", str(repo_path), "config", "--local", "--get", key])
    return out or None


def _set_local(repo_path: Path, key: str, value: str) -> None:
    _run(["git", "-C", str(repo_path), "config", "--local", key, value])
