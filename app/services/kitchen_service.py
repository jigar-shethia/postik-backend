"""
Kitchen Geospatial, Zone Resolution & Operating-Hours Service
=============================================================
Pure domain logic for:
1. Haversine great-circle distance calculation between user coordinates and kitchens.
2. Concentric radius-based DeliveryZone selection with deterministic tie-breaking.
3. Timezone-aware operating-hours evaluation (split shifts + overnight windows).
4. Total ETA calculation (kitchen prep time + zone transit time).
"""

from __future__ import annotations

import datetime
import logging
import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.kitchen import DeliveryZone, Kitchen

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0088
WEEKDAY_KEYS: Tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class KitchenStatusReason(str, Enum):
    """Reason describing a kitchen's current order-acceptance state."""

    OPEN = "OPEN"
    PAUSED = "PAUSED"
    OUTSIDE_HOURS = "OUTSIDE_HOURS"
    INACTIVE = "INACTIVE"


@dataclass(frozen=True)
class KitchenStatusResult:
    """Result of evaluating whether a kitchen can currently accept orders."""

    is_open: bool
    status_reason: KitchenStatusReason
    next_open_at: Optional[datetime.datetime] = None


def haversine_distance_km(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
) -> float:
    """Calculate great-circle distance in kilometers between two WGS84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def match_delivery_zone(
    distance_km: float,
    zones: Sequence[DeliveryZone],
) -> Optional[DeliveryZone]:
    """
    Pick the best active radius zone covering `distance_km`.

    Tie-breaking order when multiple zones cover the distance:
    1. Highest `priority`
    2. Lowest `delivery_fee_cents`
    3. Smallest `radius_km`
    """
    if distance_km < 0:
        raise ValueError("distance_km must be non-negative")

    matching = [
        zone for zone in zones if zone.is_active and distance_km <= zone.radius_km
    ]
    if not matching:
        return None

    return min(
        matching,
        key=lambda z: (-z.priority, z.delivery_fee_cents, z.radius_km),
    )


def calculate_eta_minutes(kitchen: Kitchen, zone: DeliveryZone) -> int:
    """Return total estimated delivery time in minutes (prep + transit)."""
    return kitchen.prep_time_minutes + zone.estimated_delivery_minutes


def _parse_hhmm_to_minutes(value: Any) -> Optional[int]:
    """Parse 'HH:MM' (00:00 through 24:00) into minutes since midnight."""
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hours = int(parts[0])
        minutes = int(parts[1])
    except ValueError:
        return None

    if hours == 24 and minutes == 0:
        return 24 * 60
    if 0 <= hours <= 23 and 0 <= minutes <= 59:
        return hours * 60 + minutes
    return None


def _extract_day_windows(
    opening_hours: Optional[Dict[str, Any]],
    weekday_key: str,
) -> List[Tuple[int, int]]:
    """Extract valid (open_minutes, close_minutes) tuples for a weekday key."""
    if not isinstance(opening_hours, dict):
        return []
    raw_windows = opening_hours.get(weekday_key)
    if not isinstance(raw_windows, list):
        return []

    parsed: List[Tuple[int, int]] = []
    for entry in raw_windows:
        if not isinstance(entry, dict):
            continue
        open_min = _parse_hhmm_to_minutes(entry.get("open"))
        close_min = _parse_hhmm_to_minutes(entry.get("close"))
        if open_min is None or close_min is None or open_min == close_min:
            continue
        parsed.append((open_min, close_min))
    return parsed


def _resolve_timezone(timezone_name: str) -> ZoneInfo:
    """Resolve an IANA timezone name, falling back to UTC if invalid."""
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        logger.warning("Invalid kitchen timezone '%s'; falling back to UTC", timezone_name)
        return ZoneInfo("UTC")


def _is_within_windows(
    opening_hours: Optional[Dict[str, Any]],
    local_now: datetime.datetime,
) -> bool:
    """Check today's same-day/overnight starts and yesterday's overnight carryovers."""
    local_minute = local_now.hour * 60 + local_now.minute
    today_idx = local_now.weekday()
    yesterday_idx = (today_idx - 1) % 7

    for open_min, close_min in _extract_day_windows(opening_hours, WEEKDAY_KEYS[today_idx]):
        if open_min < close_min:
            if open_min <= local_minute < close_min:
                return True
        else:
            # Overnight shift starting today (e.g. 18:00 -> 02:00)
            if local_minute >= open_min:
                return True

    for open_min, close_min in _extract_day_windows(opening_hours, WEEKDAY_KEYS[yesterday_idx]):
        # Overnight shift carried over from yesterday past midnight
        if close_min < open_min and local_minute < close_min:
            return True

    return False


def _find_next_open_at(
    opening_hours: Optional[Dict[str, Any]],
    local_now: datetime.datetime,
    tz: ZoneInfo,
) -> Optional[datetime.datetime]:
    """Scan up to 7 days forward to find the next opening timestamp in UTC."""
    if not opening_hours:
        return None

    for day_offset in range(8):
        candidate_date = local_now.date() + datetime.timedelta(days=day_offset)
        weekday_key = WEEKDAY_KEYS[candidate_date.weekday()]
        windows = sorted(
            _extract_day_windows(opening_hours, weekday_key),
            key=lambda w: w[0],
        )
        for open_min, _ in windows:
            # Skip invalid 24:00 open start
            if open_min >= 24 * 60:
                continue
            open_time = datetime.time(open_min // 60, open_min % 60)
            candidate_local = datetime.datetime.combine(candidate_date, open_time, tzinfo=tz)
            if candidate_local > local_now:
                return candidate_local.astimezone(datetime.timezone.utc)
    return None


def evaluate_kitchen_status(
    kitchen: Kitchen,
    now_utc: Optional[datetime.datetime] = None,
) -> KitchenStatusResult:
    """
    Evaluate whether a kitchen is currently open for orders.

    Empty `opening_hours` defaults to closed (`OUTSIDE_HOURS`) for safety.
    """
    if not kitchen.is_active:
        return KitchenStatusResult(
            is_open=False,
            status_reason=KitchenStatusReason.INACTIVE,
            next_open_at=None,
        )

    if not kitchen.is_accepting_orders:
        return KitchenStatusResult(
            is_open=False,
            status_reason=KitchenStatusReason.PAUSED,
            next_open_at=None,
        )

    if now_utc is None:
        reference_utc = datetime.datetime.now(datetime.timezone.utc)
    elif now_utc.tzinfo is None:
        reference_utc = now_utc.replace(tzinfo=datetime.timezone.utc)
    else:
        reference_utc = now_utc.astimezone(datetime.timezone.utc)

    tz = _resolve_timezone(kitchen.timezone)
    local_now = reference_utc.astimezone(tz)

    if _is_within_windows(kitchen.opening_hours, local_now):
        return KitchenStatusResult(
            is_open=True,
            status_reason=KitchenStatusReason.OPEN,
            next_open_at=None,
        )

    next_open = _find_next_open_at(kitchen.opening_hours, local_now, tz)
    return KitchenStatusResult(
        is_open=False,
        status_reason=KitchenStatusReason.OUTSIDE_HOURS,
        next_open_at=next_open,
    )
