from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    root: Path
    database: Path
    files: Path
    outputs: Path
    temp: Path
    backups: Path
    logs: Path

    @classmethod
    def resolve(cls) -> "AppPaths":
        override = os.environ.get("SMS_SEGMENTER_DATA_DIR", "").strip()
        if override:
            root = Path(override).expanduser().resolve()
        elif sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            root = Path(local_app_data) / "SetarehAvval" / "SmsCampaignSegmenter"
        else:
            root = Path.home() / ".local" / "share" / "sms-campaign-segmenter"
        return cls(
            root=root,
            database=root / "segmenter.sqlite3",
            files=root / "files",
            outputs=root / "outputs",
            temp=root / "temp",
            backups=root / "backups",
            logs=root / "logs",
        )

    def ensure(self) -> None:
        for path in (self.root, self.files, self.outputs, self.temp, self.backups, self.logs):
            path.mkdir(parents=True, exist_ok=True)


def resource_path(relative: str) -> Path:
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return bundle_root / relative

