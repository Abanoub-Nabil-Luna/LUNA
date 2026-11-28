"""Pure reminder policy for local Control Tower database backups."""
from datetime import datetime, timedelta
from typing import Optional


def backup_reminder_due(
    last_backup_at: Optional[datetime],
    last_reminded_at: Optional[datetime],
    now: datetime,
    interval_days: int = 7,
    repeat_after_hours: int = 24,
) -> bool:
    """Return whether a local backup reminder should be shown.

    This function never creates backups or touches files. A reminder is due
    when no backup exists (or the latest backup is old enough) and the user
    has not already been reminded inside the cooldown window.
    """
    if not isinstance(now, datetime):
        raise TypeError("now must be a datetime.")
    if isinstance(interval_days, bool) or not isinstance(interval_days, int):
        raise ValueError("interval_days must be an integer.")
    if not 1 <= interval_days <= 90:
        raise ValueError("interval_days must be between 1 and 90.")
    if isinstance(repeat_after_hours, bool) or not isinstance(repeat_after_hours, int):
        raise ValueError("repeat_after_hours must be an integer.")
    if not 1 <= repeat_after_hours <= 168:
        raise ValueError("repeat_after_hours must be between 1 and 168.")
    if last_backup_at is not None and not isinstance(last_backup_at, datetime):
        raise TypeError("last_backup_at must be a datetime or None.")
    if last_reminded_at is not None and not isinstance(last_reminded_at, datetime):
        raise TypeError("last_reminded_at must be a datetime or None.")

    if last_backup_at is not None:
        if now - last_backup_at < timedelta(days=interval_days):
            return False
    if last_reminded_at is not None:
        if now - last_reminded_at < timedelta(hours=repeat_after_hours):
            return False
    return True
