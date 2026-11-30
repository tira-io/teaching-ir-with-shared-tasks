from pandas import Timestamp
from pytest import mark, raises

from cli.utils import group_user_name, parse_form_timestamp


@mark.parametrize(
    ("prefix", "group", "expected"),
    [
        ("ir-25", "Team 1", "ir-25-team-1"),
        ("ir-25", "  Die Sucher!  ", "ir-25-die-sucher"),
        ("ir-25", "Schöne Grüße", "ir-25-schone-grusse"),
    ],
)
def test_group_user_name(prefix: str, group: str, expected: str) -> None:
    assert group_user_name(prefix, group) == expected


@mark.parametrize(
    ("timestamp", "expected"),
    [
        ("2026/11/25 1:22:32 PM MEZ", Timestamp(2026, 11, 25, 13, 22, 32)),
        ("2026/10/12 3:11:22 AM OESZ", Timestamp(2026, 10, 12, 3, 11, 22)),
        ("12.10.2026 15:11:22", Timestamp(2026, 10, 12, 15, 11, 22)),
    ],
)
def test_parse_form_timestamp(timestamp: str, expected: Timestamp) -> None:
    assert parse_form_timestamp(timestamp) == expected


def test_parse_form_timestamp_invalid() -> None:
    with raises(ValueError):
        parse_form_timestamp("yesterday")
    with raises(ValueError):
        parse_form_timestamp("")
