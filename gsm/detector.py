"""Discover candidate GitHub accounts on the user's Mac.

Two sources are inspected:

1. ``~/.ssh/config`` — any ``Host`` block whose ``HostName`` resolves to
   github.com (or whose pattern itself contains ``github``) is treated as a
   candidate account, using the block's ``IdentityFile`` as the key.
2. ``~/.ssh/`` — private key files (anything that has a matching ``.pub``,
   minus the .pub itself) are listed so the user can attach an account to a
   key not currently referenced by ssh_config.

The detector returns ``DetectedAccount`` objects: lightweight dicts of fields
that the UI / accounts module will turn into proper ``Account`` records.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .ssh_config import SSH_DIR, SSHConfig, expand_path


@dataclass
class DetectedAccount:
    suggested_name: str
    ssh_key_path: str
    ssh_host_alias: str | None  # e.g. "github.com" or "github-work"
    source: str  # "ssh_config" or "ssh_keys"
    git_email_guess: str | None = None


def _is_github_host(host_pattern: str, hostname: str | None) -> bool:
    p = host_pattern.lower()
    h = (hostname or "").lower()
    return "github.com" in p or "github" in p or "github.com" in h


def _list_private_keys(ssh_dir: Path = SSH_DIR) -> list[Path]:
    """Return paths to private keys in ``ssh_dir``.

    Heuristic: files that have a sibling ``<name>.pub`` and whose own name is
    not ``.pub``, plus common defaults (``id_rsa``, ``id_ed25519``, ``id_ecdsa``,
    ``id_dsa``) even without a .pub.
    """
    if not ssh_dir.exists():
        return []
    candidates: set[Path] = set()
    for child in ssh_dir.iterdir():
        if not child.is_file():
            continue
        if child.suffix == ".pub":
            priv = child.with_suffix("")
            if priv.exists() and priv.is_file():
                candidates.add(priv)
        elif child.name in {"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"}:
            candidates.add(child)
    excluded = {"config", "known_hosts", "known_hosts.old", "authorized_keys"}
    return sorted(p for p in candidates if p.name not in excluded)


def _email_from_pubkey(priv_key: Path) -> str | None:
    """OpenSSH public keys typically end with a comment that's often an email."""
    pub = priv_key.with_suffix(priv_key.suffix + ".pub") if priv_key.suffix else priv_key.with_name(priv_key.name + ".pub")
    if not pub.exists():
        return None
    try:
        text = pub.read_text().strip()
    except OSError:
        return None
    parts = text.split(None, 2)
    if len(parts) >= 3:
        comment = parts[2]
        if re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", comment):
            return comment
    return None


def detect_accounts() -> list[DetectedAccount]:
    """Scan ssh_config and ~/.ssh for likely GitHub accounts."""
    found: list[DetectedAccount] = []
    seen_keys: set[str] = set()

    cfg = SSHConfig.load()
    for hb in cfg.host_blocks():
        hostname = hb.get("HostName")
        if not any(_is_github_host(p, hostname) for p in hb.patterns):
            continue
        identity = hb.get("IdentityFile")
        if not identity:
            continue
        key_path = expand_path(identity)
        host_alias = hb.patterns[0] if hb.patterns else None
        suggested = host_alias if host_alias and host_alias != "github.com" else Path(key_path).stem
        suggested = _prettify_name(suggested)
        email_guess = _email_from_pubkey(Path(key_path))
        found.append(
            DetectedAccount(
                suggested_name=suggested,
                ssh_key_path=key_path,
                ssh_host_alias=host_alias,
                source="ssh_config",
                git_email_guess=email_guess,
            )
        )
        seen_keys.add(key_path)

    for priv in _list_private_keys():
        key_path = str(priv)
        if key_path in seen_keys:
            continue
        email_guess = _email_from_pubkey(priv)
        found.append(
            DetectedAccount(
                suggested_name=_prettify_name(priv.stem),
                ssh_key_path=key_path,
                ssh_host_alias=None,
                source="ssh_keys",
                git_email_guess=email_guess,
            )
        )
    return found


def _prettify_name(raw: str) -> str:
    cleaned = raw
    prefixes = (
        "id_ed25519_",
        "id_rsa_",
        "id_ecdsa_",
        "id_dsa_",
        "github.com-",
        "github.com_",
        "github-",
        "github_",
        "git-",
    )
    for prefix in prefixes:
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
            break
    cleaned = cleaned.replace("_", " ").replace("-", " ").strip()
    if not cleaned or cleaned in {"id ed25519", "id rsa", "id ecdsa", "id dsa"}:
        return raw
    return cleaned.title()
