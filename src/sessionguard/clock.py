"""JST の現在時刻"""

from datetime import datetime
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def now_jst() -> datetime:
    """JST の現在時刻（タイムゾーン付き）を返す"""
    return datetime.now(JST)
