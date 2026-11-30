"""
Generic helpers shared across the CLI modules.
"""

from pandas import Timestamp, to_datetime
from slugify import slugify

# Google Sheets exports timestamps like "2026/10/12 3:11:22 PM OESZ" or
# "12.10.2026 15:11:22", depending on the locale.
_TIMESTAMP_FORMATS = ("%Y/%m/%d %I:%M:%S %p", "%d.%m.%Y %H:%M:%S")


def group_user_name(project_prefix: str, group: str) -> str:
    group = slugify(group)
    return f"{project_prefix}-{group}"


def parse_form_timestamp(timestamp: str) -> Timestamp:
    """Parse a Google Forms/Sheets submission timestamp in any known locale."""
    # Strip trailing time zone abbreviations (e.g., "OESZ"), not parseable.
    parts = timestamp.strip().split(" ")
    if len(parts) > 1 and parts[-1].isalpha() and parts[-1] not in ("AM", "PM"):
        parts = parts[:-1]
    timestamp = " ".join(parts)
    if not timestamp:
        raise ValueError("Empty timestamp.")
    for timestamp_format in _TIMESTAMP_FORMATS:
        try:
            return to_datetime(timestamp, format=timestamp_format)
        except ValueError:
            continue
    raise ValueError(f"Could not parse timestamp: {timestamp}")
