"""Approximate local sunrise and sunset times using NOAA equations."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone, tzinfo


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sunrise_sunset(
    day: date,
    latitude: float,
    longitude: float,
    tz: tzinfo,
) -> tuple[time, time]:
    """Return ``(sunrise, sunset)`` local times for a date and location.

    Longitude is positive east of Greenwich.  Raises ``ValueError`` when the
    sun does not cross the horizon on that date (polar day/night).
    """
    if not -90.0 <= latitude <= 90.0:
        raise ValueError("Latitude must be between -90 and 90")
    if not -180.0 <= longitude <= 180.0:
        raise ValueError("Longitude must be between -180 and 180")
    days_in_year = 366 if (day.year % 4 == 0 and (day.year % 100 != 0 or day.year % 400 == 0)) else 365
    n = day.timetuple().tm_yday
    gamma = 2.0 * math.pi / days_in_year * (n - 1)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    lat_rad = math.radians(latitude)
    cos_ha = math.cos(math.radians(90.833)) / (
        math.cos(lat_rad) * math.cos(decl)
    ) - math.tan(lat_rad) * math.tan(decl)
    if cos_ha < -1.0 or cos_ha > 1.0:
        raise ValueError("Sunrise/sunset is unavailable at this latitude today")
    ha = math.degrees(math.acos(_clamp(cos_ha, -1.0, 1.0)))
    sunrise_utc_minutes = 720.0 - 4.0 * (longitude + ha) - eqtime
    sunset_utc_minutes = 720.0 - 4.0 * (longitude - ha) - eqtime
    midnight = datetime.combine(day, time(0, 0), tzinfo=timezone.utc)
    sunrise = (
        midnight + timedelta(minutes=sunrise_utc_minutes)
    ).astimezone(tz)
    sunset = (
        midnight + timedelta(minutes=sunset_utc_minutes)
    ).astimezone(tz)

    def rounded_time(moment: datetime) -> time:
        total = int(round((moment.hour * 60 + moment.minute) + moment.second / 60.0))
        total %= 24 * 60
        return time(total // 60, total % 60)

    return rounded_time(sunrise), rounded_time(sunset)
