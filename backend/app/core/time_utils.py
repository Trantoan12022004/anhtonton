from datetime import date, datetime, timedelta, timezone

GMT7_TZ = timezone(timedelta(hours=7))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def now_gmt7() -> datetime:
    return datetime.now(GMT7_TZ)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_gmt7(dt: datetime | None) -> datetime | None:
    utc_dt = ensure_utc(dt)
    if utc_dt is None:
        return None
    return utc_dt.astimezone(GMT7_TZ)


def gmt7_today_str(ref: datetime | None = None) -> str:
    dt = to_gmt7(ref) if ref is not None else now_gmt7()
    assert dt is not None
    return dt.strftime("%Y-%m-%d")


def to_gmt7_date_str(dt: datetime | None) -> str | None:
    g7 = to_gmt7(dt)
    if g7 is None:
        return None
    return g7.strftime("%Y-%m-%d")


def days_since_gmt7_date(
    date_str: str | None,
    *,
    today_str: str | None = None,
) -> int | None:
    raw = (date_str or "").strip()
    if not raw:
        return None
    try:
        used_d = date.fromisoformat(raw[:10])
        today_d = date.fromisoformat((today_str or gmt7_today_str())[:10])
    except ValueError:
        return None
    return max(0, (today_d - used_d).days)
