"""
STORY-03 Unit Tests: Kitchen, DeliveryZone & User Role Schemas
==============================================================
"""

import datetime
import uuid

import pytest
from pydantic import ValidationError

from app.models.user import User, UserRole
from app.schemas.auth import UserResponse
from app.schemas.kitchen import (
    DeliveryZoneCreate,
    KitchenCreate,
    KitchenStatusUpdate,
    OpeningHoursWindow,
)


def test_user_response_includes_role_and_kitchen_id():
    kitchen_id = uuid.uuid4()
    staff = User(
        id=uuid.uuid4(),
        phone="+919876543210",
        name="Chef Arjun",
        role=UserRole.KITCHEN_STAFF.value,
        kitchen_id=kitchen_id,
        is_active=True,
        created_at=datetime.datetime.now(datetime.timezone.utc),
    )
    dto = UserResponse.model_validate(staff)
    assert dto.role == "kitchen_staff"
    assert dto.kitchen_id == kitchen_id


def test_kitchen_create_validates_coordinates_timezone_currency_and_hours():
    valid = KitchenCreate(
        name="  Postik Indiranagar  ",
        slug="postik-indiranagar",
        address_line="100 Feet Road",
        city="Bengaluru",
        latitude=12.9784,
        longitude=77.6408,
        currency="inr",
        opening_hours={"mon": [OpeningHoursWindow(open="10:00", close="23:00")]},
    )
    assert valid.name == "Postik Indiranagar"
    assert valid.currency == "INR"
    assert valid.timezone == "Asia/Kolkata"

    with pytest.raises(ValidationError):
        KitchenCreate(
            name="Bad Lat",
            slug="bad-lat",
            address_line="100 Feet Road",
            city="Bengaluru",
            latitude=120.0,
            longitude=77.6408,
        )

    with pytest.raises(ValidationError):
        KitchenCreate(
            name="Bad TZ",
            slug="bad-tz",
            address_line="100 Feet Road",
            city="Bengaluru",
            latitude=12.9,
            longitude=77.6,
            timezone="Mars/Olympus",
        )

    with pytest.raises(ValidationError):
        KitchenCreate(
            name="Bad Day",
            slug="bad-day",
            address_line="100 Feet Road",
            city="Bengaluru",
            latitude=12.9,
            longitude=77.6,
            opening_hours={"monday": [{"open": "10:00", "close": "22:00"}]},
        )

    with pytest.raises(ValidationError):
        OpeningHoursWindow(open="24:00", close="02:00")


def test_delivery_zone_and_status_update_validation():
    zone = DeliveryZoneCreate(name="Inner 3km", radius_km=3.0, delivery_fee_cents=2500)
    assert zone.radius_km == 3.0

    with pytest.raises(ValidationError):
        DeliveryZoneCreate(name="Zero", radius_km=0)

    with pytest.raises(ValidationError):
        KitchenStatusUpdate()

    status_patch = KitchenStatusUpdate(is_accepting_orders=False)
    assert status_patch.is_accepting_orders is False
