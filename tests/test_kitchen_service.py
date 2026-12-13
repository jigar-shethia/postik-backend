"""
STORY-02 Unit Tests: Geospatial, Zone Resolution & Operating-Hours Service
==========================================================================
"""

import datetime
import uuid

import pytest

from app.models.kitchen import DeliveryZone, Kitchen
from app.services.kitchen_service import (
    KitchenStatusReason,
    calculate_eta_minutes,
    evaluate_kitchen_status,
    haversine_distance_km,
    match_delivery_zone,
)


def _make_kitchen(**overrides) -> Kitchen:
    defaults = {
        "id": uuid.uuid4(),
        "name": "Postik Indiranagar",
        "slug": "postik-indiranagar",
        "address_line": "100 Feet Road",
        "city": "Bengaluru",
        "latitude": 12.9784,
        "longitude": 77.6408,
        "timezone": "Asia/Kolkata",
        "currency": "INR",
        "opening_hours": {},
        "prep_time_minutes": 20,
        "is_accepting_orders": True,
        "is_active": True,
    }
    defaults.update(overrides)
    return Kitchen(**defaults)


def _make_zone(**overrides) -> DeliveryZone:
    defaults = {
        "id": uuid.uuid4(),
        "kitchen_id": uuid.uuid4(),
        "name": "Zone",
        "radius_km": 3.0,
        "priority": 0,
        "min_order_amount_cents": 14900,
        "delivery_fee_cents": 2500,
        "estimated_delivery_minutes": 15,
        "is_active": True,
    }
    defaults.update(overrides)
    return DeliveryZone(**defaults)


def test_haversine_distance_accuracy():
    # Indiranagar (12.9784, 77.6408) -> Koramangala (12.9352, 77.6245) ~ 5.1 km
    distance = haversine_distance_km(12.9784, 77.6408, 12.9352, 77.6245)
    assert 4.8 <= distance <= 5.4
    assert haversine_distance_km(12.9784, 77.6408, 12.9784, 77.6408) == pytest.approx(0.0, abs=1e-9)


def test_match_delivery_zone_priority_and_tie_breaking():
    inner = _make_zone(name="Inner 3km", radius_km=3.0, priority=10, delivery_fee_cents=2500)
    outer = _make_zone(name="Outer 6km", radius_km=6.0, priority=5, delivery_fee_cents=4500)
    inactive_vip = _make_zone(name="Inactive VIP", radius_km=10.0, priority=99, is_active=False)

    # Within 2.0 km -> matches inner & outer, picks inner by priority
    winner = match_delivery_zone(2.0, [outer, inner, inactive_vip])
    assert winner is not None
    assert winner.name == "Inner 3km"

    # Exactly on 3.0 km boundary -> still matches inner
    boundary = match_delivery_zone(3.0, [outer, inner])
    assert boundary is not None
    assert boundary.name == "Inner 3km"

    # At 4.5 km -> only outer matches
    mid = match_delivery_zone(4.5, [outer, inner])
    assert mid is not None
    assert mid.name == "Outer 6km"

    # Beyond all zones -> None
    assert match_delivery_zone(7.5, [outer, inner]) is None

    # Equal priority -> breaks tie by lowest delivery fee, then smallest radius
    promo_a = _make_zone(name="Promo 4km", radius_km=4.0, priority=10, delivery_fee_cents=1500)
    promo_b = _make_zone(name="Promo 3km", radius_km=3.0, priority=10, delivery_fee_cents=1500)
    tie_winner = match_delivery_zone(2.5, [promo_a, promo_b])
    assert tie_winner is not None
    assert tie_winner.name == "Promo 3km"


def test_calculate_eta_minutes():
    kitchen = _make_kitchen(prep_time_minutes=22)
    zone = _make_zone(estimated_delivery_minutes=18)
    assert calculate_eta_minutes(kitchen, zone) == 40


def test_evaluate_kitchen_status_flags_and_empty_hours():
    now_utc = datetime.datetime(2026, 12, 14, 7, 0, tzinfo=datetime.timezone.utc)  # 12:30 IST Monday

    inactive = _make_kitchen(is_active=False)
    res_inactive = evaluate_kitchen_status(inactive, now_utc=now_utc)
    assert res_inactive.is_open is False
    assert res_inactive.status_reason == KitchenStatusReason.INACTIVE
    assert res_inactive.next_open_at is None

    paused = _make_kitchen(is_accepting_orders=False, opening_hours={"mon": [{"open": "10:00", "close": "23:00"}]})
    res_paused = evaluate_kitchen_status(paused, now_utc=now_utc)
    assert res_paused.is_open is False
    assert res_paused.status_reason == KitchenStatusReason.PAUSED
    assert res_paused.next_open_at is None

    empty_hours = _make_kitchen(opening_hours={})
    res_empty = evaluate_kitchen_status(empty_hours, now_utc=now_utc)
    assert res_empty.is_open is False
    assert res_empty.status_reason == KitchenStatusReason.OUTSIDE_HOURS
    assert res_empty.next_open_at is None


def test_evaluate_kitchen_status_split_shifts_and_next_open_at():
    kitchen = _make_kitchen(
        timezone="Asia/Kolkata",
        opening_hours={
            "mon": [
                {"open": "11:00", "close": "15:00"},
                {"open": "18:00", "close": "23:00"},
            ],
            "tue": [{"open": "10:00", "close": "22:00"}],
        },
    )

    # Monday 12:30 IST = 07:00 UTC -> OPEN (lunch shift)
    res_lunch = evaluate_kitchen_status(
        kitchen,
        now_utc=datetime.datetime(2026, 12, 14, 7, 0, tzinfo=datetime.timezone.utc),
    )
    assert res_lunch.is_open is True
    assert res_lunch.status_reason == KitchenStatusReason.OPEN
    assert res_lunch.next_open_at is None

    # Monday 16:00 IST = 10:30 UTC -> CLOSED between shifts, next open Monday 18:00 IST (12:30 UTC)
    res_gap = evaluate_kitchen_status(
        kitchen,
        now_utc=datetime.datetime(2026, 12, 14, 10, 30, tzinfo=datetime.timezone.utc),
    )
    assert res_gap.is_open is False
    assert res_gap.status_reason == KitchenStatusReason.OUTSIDE_HOURS
    assert res_gap.next_open_at == datetime.datetime(2026, 12, 14, 12, 30, tzinfo=datetime.timezone.utc)


def test_evaluate_kitchen_status_overnight_window_across_midnight():
    # Monday night 18:00 -> Tuesday 02:00 IST
    kitchen = _make_kitchen(
        timezone="Asia/Kolkata",
        opening_hours={
            "mon": [{"open": "18:00", "close": "02:00"}],
            "tue": [{"open": "18:00", "close": "02:00"}],
        },
    )

    # Tuesday 01:15 IST = Monday 19:45 UTC (2026-12-14 19:45 UTC) -> OPEN via Monday's overnight shift
    res_after_midnight = evaluate_kitchen_status(
        kitchen,
        now_utc=datetime.datetime(2026, 12, 14, 19, 45, tzinfo=datetime.timezone.utc),
    )
    assert res_after_midnight.is_open is True
    assert res_after_midnight.status_reason == KitchenStatusReason.OPEN

    # Tuesday 02:00 IST = Monday 20:30 UTC -> CLOSED (end boundary is exclusive), next open Tuesday 18:00 IST (12:30 UTC)
    res_closed_at_two = evaluate_kitchen_status(
        kitchen,
        now_utc=datetime.datetime(2026, 12, 14, 20, 30, tzinfo=datetime.timezone.utc),
    )
    assert res_closed_at_two.is_open is False
    assert res_closed_at_two.status_reason == KitchenStatusReason.OUTSIDE_HOURS
    assert res_closed_at_two.next_open_at == datetime.datetime(2026, 12, 15, 12, 30, tzinfo=datetime.timezone.utc)
