"""Works out calendar months in UTC. No database, no HTTP."""

from datetime import UTC, datetime


def month_bounds(moment: datetime) -> tuple[datetime, datetime]:
    """Return the start of the UTC month that contains moment, and its end.

    The end is the first moment of the next month, so it is not included.
    moment must have a time zone.
    """

    moment = moment.astimezone(UTC)
    start = datetime(moment.year, moment.month, 1, tzinfo=UTC)
    if moment.month == 12:
        end = datetime(moment.year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(moment.year, moment.month +1, 1, tzinfo=UTC)
    return start, end
