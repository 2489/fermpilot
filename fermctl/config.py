"""Where the ITC's address, key and data-point map live: ~/.fermctl/itc.json, outside the repo (FC-229)."""

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .itc import DpMap


def home() -> Path:
    return Path(os.environ.get("FERMCTL_HOME") or Path.home() / ".fermctl")


@dataclass
class ItcConfig:
    device_id: str = ""
    address: str = ""
    local_key: str = field(default="", repr=False)   # never printed
    version: float = 3.4
    persist: bool = True
    dp: DpMap = field(default_factory=DpMap)

    @classmethod
    def load(cls, folder: Path) -> "ItcConfig":
        data = json.loads((folder / "itc.json").read_text(encoding="utf-8"))
        data["dp"] = DpMap(**data.get("dp", {}))
        return cls(**data)

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "itc.json"
        new = path.with_suffix(".new")
        new.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
        new.chmod(0o600)                             # no effect on Windows, where the user folder is private
        new.replace(path)
