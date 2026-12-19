import logging
import os
from datetime import time

import pytest

from sessionguard.config import (
    ConfigError,
    ConfigWatcher,
    TimeWindow,
    UserConfig,
    load_config,
    parse_config,
    parse_time,
)

EXAMPLE = """
check_interval_seconds = 30
enable_logout = false
warning_minutes_before = 3
grace_seconds = 45

[[users]]
user_name = "yuika"
max_daily_usage_minutes = 60

[[users.prohibited_time_windows]]
start = "20:00"
end = "08:00"
memo = "夜"

[[users]]
user_name = "PC01\\\\taro"
"""


def test_load_example(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(EXAMPLE, encoding="utf-8")
    c = load_config(path)
    assert c.check_interval_seconds == 30
    assert c.enable_logout is False
    assert c.warning_minutes_before == 3
    assert c.grace_seconds == 45
    assert [u.user_name for u in c.users] == ["yuika", "PC01\\taro"]
    assert c.users[0].max_daily_usage_minutes == 60
    assert c.users[0].prohibited_time_windows == (TimeWindow(time(20), time(8), "夜"),)
    assert c.users[1].max_daily_usage_minutes == 0


def test_repo_example_config_is_valid():
    root = os.path.dirname(os.path.dirname(__file__))
    c = load_config(__import__("pathlib").Path(root) / "config.example.toml")
    assert c.users


@pytest.mark.parametrize("value, expected", [("08:00", time(8)), ("8:05", time(8, 5)), ("23:59", time(23, 59))])
def test_parse_time(value, expected):
    assert parse_time(value) == expected


@pytest.mark.parametrize("value", ["24:00", "12:60", "1200", "", None, 800])
def test_parse_time_invalid(value):
    with pytest.raises(ValueError):
        parse_time(value)


def test_clamp_and_negative_values(caplog):
    with caplog.at_level(logging.WARNING):
        c = parse_config({"check_interval_seconds": 1, "grace_seconds": 9999, "warning_minutes_before": -1})
    assert c.check_interval_seconds == 5
    assert c.grace_seconds == 600
    assert c.warning_minutes_before == 0
    assert len(caplog.records) == 3


def test_invalid_window_is_ignored_but_user_kept(caplog):
    c = parse_config(
        {
            "users": [
                {
                    "user_name": "a",
                    "prohibited_time_windows": [
                        {"start": "25:00", "end": "08:00"},
                        {"start": "12:00", "end": "13:00"},
                    ],
                }
            ]
        }
    )
    assert c.users[0].prohibited_time_windows == (TimeWindow(time(12), time(13)),)


def test_empty_and_duplicate_users():
    c = parse_config({"users": [{"user_name": ""}, {"user_name": "A"}, {"user_name": "a", "max_daily_usage_minutes": 5}]})
    assert [u.user_name for u in c.users] == ["A"]


@pytest.mark.parametrize("data", [{"check_interval_seconds": "30"}, {"enable_logout": "yes"}, {"users": {}}])
def test_type_errors(data):
    with pytest.raises(ConfigError):
        parse_config(data)


@pytest.mark.parametrize(
    "config_name, user, domain, expected",
    [
        ("yuika", "Yuika", "PC01", True),
        ("PC01\\yuika", "yuika", "pc01", True),
        ("PC01\\yuika", "yuika", "OTHER", False),
        ("yuika@pc01", "YUIKA", "PC01", True),
        ("yuika", "taro", "PC01", False),
    ],
)
def test_user_matches(config_name, user, domain, expected):
    assert UserConfig(config_name).matches(user, domain) is expected


def test_watcher_reload_and_keep_previous_on_error(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[[users]]\nuser_name = "a"\n', encoding="utf-8")
    w = ConfigWatcher(path)
    assert [u.user_name for u in w.reload_if_changed().users] == ["a"]

    path.write_text("[[users]\nbroken", encoding="utf-8")
    os.utime(path, (1, 1))
    assert [u.user_name for u in w.reload_if_changed().users] == ["a"]

    path.write_text('[[users]]\nuser_name = "b"\n', encoding="utf-8")
    os.utime(path, (2, 2))
    assert [u.user_name for u in w.reload_if_changed().users] == ["b"]


def test_watcher_missing_file(tmp_path):
    w = ConfigWatcher(tmp_path / "none.toml")
    assert w.reload_if_changed().users == ()
