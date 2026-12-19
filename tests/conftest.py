from datetime import datetime, timedelta

import pytest

from sessionguard.clock import JST
from sessionguard.windows_session import Session


def jst(y, mo, d, h=0, mi=0, s=0) -> datetime:
    return datetime(y, mo, d, h, mi, s, tzinfo=JST)


class FakeClock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeSessionApi:
    def __init__(self):
        self.sessions: list[Session] = []
        self.messages: list[tuple[int, str]] = []
        self.logoffs: list[int] = []

    def list_sessions(self) -> list[Session]:
        return list(self.sessions)

    def notify(self, session_id: int, title: str, message: str) -> bool:
        self.messages.append((session_id, message))
        return True

    def logoff(self, session_id: int) -> bool:
        self.logoffs.append(session_id)
        self.sessions = [s for s in self.sessions if s.session_id != session_id]
        return True


@pytest.fixture
def fake_api() -> FakeSessionApi:
    return FakeSessionApi()
