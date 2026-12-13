"""
STORY-01 Automated Tests: Kitchen, DeliveryZone & User Role Models
==================================================================
Verifies schema defaults, relationships, cascade deletion, and check constraints.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DeliveryZone, Kitchen, User, UserRole


@pytest.mark.asyncio
async def test_kitchen_and_delivery_zone_defaults_and_cascade(test_db: AsyncSession):
    kitchen = Kitchen(
        name="Postik Indiranagar",
        slug="postik-indiranagar",
        address_line="100 Feet Road, Indiranagar",
        city="Bengaluru",
        latitude=12.9784,
        longitude=77.6408,
        opening_hours={"mon": [{"open": "10:00", "close": "23:00"}]},
    )
    zone_inner = DeliveryZone(
        kitchen=kitchen,
        name="Inner 3km",
        radius_km=3.0,
        priority=10,
        min_order_amount_cents=14900,
        delivery_fee_cents=2500,
        free_delivery_threshold_cents=49900,
        estimated_delivery_minutes=15,
    )
    zone_outer = DeliveryZone(
        kitchen=kitchen,
        name="Outer 6km",
        radius_km=6.0,
        priority=5,
        min_order_amount_cents=24900,
        delivery_fee_cents=4500,
        estimated_delivery_minutes=25,
    )

    test_db.add(kitchen)
    await test_db.commit()
    await test_db.refresh(kitchen)

    assert kitchen.currency == "INR"
    assert kitchen.timezone == "Asia/Kolkata"
    assert kitchen.prep_time_minutes == 20
    assert kitchen.is_accepting_orders is True
    assert kitchen.is_active is True
    assert len(kitchen.delivery_zones) == 2

    # Deleting kitchen cascades to delivery zones
    await test_db.delete(kitchen)
    await test_db.commit()

    remaining_zones = (await test_db.scalars(select(DeliveryZone))).all()
    assert remaining_zones == []


@pytest.mark.asyncio
async def test_user_role_defaults_and_staff_assignment(test_db: AsyncSession):
    kitchen = Kitchen(
        name="Postik Koramangala",
        slug="postik-koramangala",
        address_line="80 Feet Road, Koramangala",
        city="Bengaluru",
        latitude=12.9352,
        longitude=77.6245,
        opening_hours={},
    )
    test_db.add(kitchen)
    await test_db.flush()

    customer = User(phone="+919876543210", name="Customer One")
    staff = User(
        phone="+919876543211",
        name="Kitchen Lead",
        role=UserRole.KITCHEN_STAFF.value,
        kitchen_id=kitchen.id,
    )
    test_db.add_all([customer, staff])
    await test_db.commit()
    await test_db.refresh(customer)
    await test_db.refresh(staff)

    assert customer.role == "customer"
    assert customer.kitchen_id is None
    assert staff.role == "kitchen_staff"
    assert staff.kitchen_id == kitchen.id


@pytest.mark.asyncio
async def test_kitchen_and_zone_check_constraints(test_db: AsyncSession):
    bad_kitchen = Kitchen(
        name="Invalid Lat Kitchen",
        slug="invalid-lat-kitchen",
        address_line="Nowhere",
        city="Bengaluru",
        latitude=95.0,
        longitude=77.6,
        opening_hours={},
    )
    test_db.add(bad_kitchen)
    with pytest.raises(IntegrityError):
        await test_db.commit()
    await test_db.rollback()

    good_kitchen = Kitchen(
        name="Valid Kitchen",
        slug="valid-kitchen",
        address_line="MG Road",
        city="Bengaluru",
        latitude=12.9716,
        longitude=77.5946,
        opening_hours={},
    )
    test_db.add(good_kitchen)
    await test_db.flush()

    bad_zone = DeliveryZone(
        kitchen_id=good_kitchen.id,
        name="Zero Radius",
        radius_km=0.0,
    )
    test_db.add(bad_zone)
    with pytest.raises(IntegrityError):
        await test_db.commit()
    await test_db.rollback()
