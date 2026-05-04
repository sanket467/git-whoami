"""Lightweight parser/writer for ``~/.ssh/config``.

We intentionally don't use a third-party SSH config library: the format is
simple enough, and we want to preserve the user's existing formatting,
comments, and unrelated Host blocks when we rewrite the file.

The parser groups the file into a list of "blocks". Each block is either:
- a ``HostBlock`` (one ``Host ...`` line plus the indented lines below it), or
- a ``RawBlock`` (anything before the first Host line, e.g. global options
  and comments).
"""

from __future__ import annotations

import datetime as _dt
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

SSH_DIR = Path.home() / ".ssh"
SSH_CONFIG_PATH = SSH_DIR / "config"


@dataclass
class HostBlock:
    """A single ``Host ...`` block from an SSH config file."""

    patterns: list[str]
    lines: list[str] = field(default_factory=list)
    leading_blank_lines: int = 0

    def matches(self, host: str) -> bool:
        return any(p == host for p in self.patterns)

    def get(self, key: str) -> str | None:
        """Return the value of a directive (case-insensitive key)."""
        key_l = key.lower()
        for line in self.lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split(None, 1)
            if len(parts) == 2 and parts[0].lower() == key_l:
                return parts[1].strip()
        return None

    def set(self, key: str, value: str) -> None:
        """Set or replace a directive while preserving indentation."""
        key_l = key.lower()
        indent = "    "
        for i, line in enumerate(self.lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split(None, 1)
            if len(parts) >= 1 and parts[0].lower() == key_l:
                leading = line[: len(line) - len(line.lstrip())]
                if leading:
                    indent = leading
                self.lines[i] = f"{indent}{key} {value}"
                return
        self.lines.append(f"{indent}{key} {value}")

    def remove(self, key: str) -> None:
        key_l = key.lower()
        self.lines = [
            ln
            for ln in self.lines
            if not (
                ln.strip()
                and not ln.strip().startswith("#")
                and ln.strip().split(None, 1)[0].lower() == key_l
            )
        ]

    def render(self) -> str:
        head = "Host " + " ".join(self.patterns)
        return "\n" * self.leading_blank_lines + "\n".join([head, *self.lines])


@dataclass
class RawBlock:
    """A run of raw lines (preamble or trailing content) that aren't part of a Host block."""

    lines: list[str] = field(default_factory=list)

    def render(self) -> str:
        return "\n".join(self.lines)


@dataclass
class SSHConfig:
    blocks: list[HostBlock | RawBlock] = field(default_factory=list)
    path: Path = SSH_CONFIG_PATH

    @classmethod
    def load(cls, path: Path = SSH_CONFIG_PATH) -> "SSHConfig":
        if not path.exists():
            return cls(blocks=[], path=path)
        text = path.read_text()
        return cls(blocks=_parse(text), path=path)

    def host_blocks(self) -> Iterable[HostBlock]:
        return [b for b in self.blocks if isinstance(b, HostBlock)]

    def find_host(self, host: str) -> HostBlock | None:
        for hb in self.host_blocks():
            if hb.matches(host):
                return hb
        return None

    def upsert_host(self, host: str) -> HostBlock:
        existing = self.find_host(host)
        if existing is not None:
            return existing
        new_block = HostBlock(patterns=[host], lines=[], leading_blank_lines=1)
        self.blocks.append(new_block)
        return new_block

    def render(self) -> str:
        parts = [b.render() for b in self.blocks]
        text = "\n".join(parts)
        if not text.endswith("\n"):
            text += "\n"
        return text

    def save(self, backup_dir: Path | None = None) -> Path | None:
        """Write the config back to disk. Returns the backup path if one was made."""
        SSH_DIR.mkdir(mode=0o700, exist_ok=True)
        backup_path: Path | None = None
        if self.path.exists() and backup_dir is not None:
            backup_dir.mkdir(parents=True, exist_ok=True)
            ts = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            backup_path = backup_dir / f"config.{ts}.bak"
            shutil.copy2(self.path, backup_path)

        text = self.render()
        self.path.write_text(text)
        try:
            self.path.chmod(0o600)
        except PermissionError:
            pass
        return backup_path


def _parse(text: str) -> list[HostBlock | RawBlock]:
    blocks: list[HostBlock | RawBlock] = []
    raw_buf: list[str] = []
    current: HostBlock | None = None
    pending_blanks = 0

    def flush_raw() -> None:
        nonlocal raw_buf
        if raw_buf:
            blocks.append(RawBlock(lines=raw_buf))
            raw_buf = []

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("host ") or stripped.lower() == "host":
            # Starting a new Host block.
            if current is not None:
                blocks.append(current)
            else:
                flush_raw()
            patterns = stripped.split(None, 1)[1].split() if " " in stripped else []
            current = HostBlock(
                patterns=patterns,
                lines=[],
                leading_blank_lines=pending_blanks,
            )
            pending_blanks = 0
        elif current is None:
            if stripped == "":
                pending_blanks += 1
                raw_buf.append(line)
            else:
                # Flush any pending blanks into the raw buffer first.
                pending_blanks = 0
                raw_buf.append(line)
        else:
            if stripped == "" and not current.lines:
                # Treat blank line right after Host as part of the block.
                current.lines.append(line)
            elif stripped == "":
                # A blank line could either belong to this block or separate it
                # from the next. Keep it in the block; cleanup happens on render.
                current.lines.append(line)
            else:
                current.lines.append(line)

    if current is not None:
        blocks.append(current)
    else:
        flush_raw()

    # Trim trailing blank lines from each HostBlock and promote them to leading_blank_lines
    # of the next block, for a cleaner round-trip.
    for i, b in enumerate(blocks):
        if isinstance(b, HostBlock):
            trailing = 0
            while b.lines and b.lines[-1].strip() == "":
                b.lines.pop()
                trailing += 1
            if trailing and i + 1 < len(blocks):
                nxt = blocks[i + 1]
                if isinstance(nxt, HostBlock):
                    nxt.leading_blank_lines += trailing

    return blocks


def expand_path(p: str) -> str:
    """Expand ~ and environment variables in an SSH config path."""
    return str(Path(p).expanduser())
