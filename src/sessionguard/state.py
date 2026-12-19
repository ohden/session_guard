"""ユーザーごとの利用時間の保持と永続化"""

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class UserUsage:
    """ユーザー1人分の当日の利用状況"""

    date: date
    accumulated_seconds: float = 0.0
    last_check: datetime | None = None

    def to_json(self) -> dict:
        return {
            "date": self.date.isoformat(),
            "accumulated_seconds": round(self.accumulated_seconds, 1),
            "last_check": self.last_check.isoformat() if self.last_check else None,
        }

    @classmethod
    def from_json(cls, data: dict) -> "UserUsage":
        last_check = data.get("last_check")
        return cls(
            date=date.fromisoformat(data["date"]),
            accumulated_seconds=float(data.get("accumulated_seconds", 0.0)),
            last_check=datetime.fromisoformat(last_check) if last_check else None,
        )


class StateStore:
    """状態ファイル（JSON）の読み書き"""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, UserUsage]:
        """状態ファイルを読み込む。存在しない・壊れている場合は空で返す"""
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {key: UserUsage.from_json(v) for key, v in data.get("users", {}).items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            logger.warning("状態ファイルを読み込めないため、利用時間 0 から開始します: %s (%s)", self.path, e)
            return {}

    def save(self, usages: dict[str, UserUsage]) -> None:
        """一時ファイルに書き込んでから置き換える"""
        data = {"users": {key: u.to_json() for key, u in usages.items()}}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
