"""Account model + JSON persistence."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APP_DIR = Path.home() / ".git-ssh-manager"
ACCOUNTS_FILE = APP_DIR / "accounts.json"
BACKUP_DIR = APP_DIR / "backups"


@dataclass
class Account:
    """One GitHub identity the user wants to switch between."""

    name: str
    git_user_name: str
    git_user_email: str
    ssh_key_path: str
    ssh_host_alias: str = "github.com"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Account":
        return cls(
            id=data.get("id", uuid.uuid4().hex[:12]),
            name=data["name"],
            git_user_name=data.get("git_user_name", ""),
            git_user_email=data.get("git_user_email", ""),
            ssh_key_path=data["ssh_key_path"],
            ssh_host_alias=data.get("ssh_host_alias", "github.com"),
        )


@dataclass
class AccountStore:
    """Loads and saves accounts from/to ``~/.git-ssh-manager/accounts.json``."""

    accounts: list[Account] = field(default_factory=list)
    path: Path = ACCOUNTS_FILE

    @classmethod
    def load(cls, path: Path = ACCOUNTS_FILE) -> "AccountStore":
        if not path.exists():
            return cls(accounts=[], path=path)
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return cls(accounts=[], path=path)
        accounts = [Account.from_dict(a) for a in data.get("accounts", [])]
        return cls(accounts=accounts, path=path)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"accounts": [a.to_dict() for a in self.accounts]}
        self.path.write_text(json.dumps(payload, indent=2))

    def add(self, account: Account) -> None:
        self.accounts.append(account)

    def update(self, account: Account) -> None:
        for i, existing in enumerate(self.accounts):
            if existing.id == account.id:
                self.accounts[i] = account
                return
        self.accounts.append(account)

    def remove(self, account_id: str) -> None:
        self.accounts = [a for a in self.accounts if a.id != account_id]

    def get(self, account_id: str) -> Account | None:
        for a in self.accounts:
            if a.id == account_id:
                return a
        return None

    def find_by_key(self, key_path: str) -> Account | None:
        target = str(Path(key_path).expanduser().resolve(strict=False))
        for a in self.accounts:
            if str(Path(a.ssh_key_path).expanduser().resolve(strict=False)) == target:
                return a
        return None
