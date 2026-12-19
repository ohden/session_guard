from types import SimpleNamespace

import pytest

from sessionguard import service


class FakeGuard:
    def __init__(self, results, interval=60, until_logout=None):
        self._until_logout = until_logout
        self.config = SimpleNamespace(check_interval_seconds=interval)
        self._results = iter(results)

    def seconds_until_logout(self):
        return self._until_logout

    def sessions_changed(self) -> bool:
        result = next(self._results)
        if isinstance(result, Exception):
            raise result
        return result


def test_wait_ends_early_when_sessions_change():
    waits = []
    guard = FakeGuard([False, OSError("一時的なエラー"), True])
    assert service.wait_next_check(guard, lambda t: waits.append(t)) is False
    assert waits == [service.SESSION_POLL_SECONDS] * 3


def test_wait_returns_true_on_stop_request():
    assert service.wait_next_check(FakeGuard([]), lambda t: True) is True


@pytest.mark.parametrize("until_logout, expected", [(None, 8), (5, 5), (300, 8)])
def test_wait_ends_after_interval_or_at_logout(monkeypatch, until_logout, expected):
    now = [0.0]
    monkeypatch.setattr(service.time, "monotonic", lambda: now[0])

    def should_stop(timeout):
        now[0] += timeout
        return False

    assert service.wait_next_check(FakeGuard([False] * 10, 8, until_logout), should_stop) is False
    assert now[0] == expected
