"""
STORY-06 Integration Tests: Role Guards, Kitchen Operator & Admin Endpoints
===========================================================================
"""

import uuid

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.kitchen import Kitchen
from app.models.user import User, UserRole
from app.services.kitchen_cache import KITCHENS_CACHE_KEY


def _all_week_24h() -> dict:
    return {
        day: [{"open": "00:00", "close": "24:00"}]
        for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    }


def _auth_headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.mark.asyncio
async def test_role_guards_block_customers_and_unassigned_staff(
    client: AsyncClient, test_db: AsyncSession
):
    customer = User(phone="+919800000001", name="Customer", role=UserRole.CUSTOMER.value)
    unassigned_staff = User(
        phone="+919800000002",
        name="Unassigned Staff",
        role=UserRole.KITCHEN_STAFF.value,
        kitchen_id=None,
    )
    test_db.add_all([customer, unassigned_staff])
    await test_db.commit()
    await test_db.refresh(customer)
    await test_db.refresh(unassigned_staff)

    cust_headers = _auth_headers(customer)
    staff_headers = _auth_headers(unassigned_staff)

    assert (await client.get("/api/v1/ops/kitchen", headers=cust_headers)).status_code == 403
    assert (
        await client.post(
            "/api/v1/admin/kitchens",
            json={
                "name": "Unauthorized Kitchen",
                "slug": "unauth-kitchen",
                "address_line": "Road",
                "city": "Bengaluru",
                "latitude": 12.9,
                "longitude": 77.6,
            },
            headers=cust_headers,
        )
    ).status_code == 403

    assert (await client.get("/api/v1/ops/kitchen", headers=staff_headers)).status_code == 403


@pytest.mark.asyncio
async def test_admin_kitchen_and_zone_crud_plus_cache_invalidation(
    client: AsyncClient, test_db: AsyncSession, test_redis: Redis
):
    admin = User(phone="+919800000010", name="Admin", role=UserRole.ADMIN.value)
    staff_user = User(phone="+919800000011", name="Chef", role=UserRole.CUSTOMER.value)
    test_db.add_all([admin, staff_user])
    await test_db.commit()
    await test_db.refresh(admin)
    await test_db.refresh(staff_user)

    admin_headers = _auth_headers(admin)
    staff_id = staff_user.id

    # 1. Create kitchen
    create_res = await client.post(
        "/api/v1/admin/kitchens",
        json={
            "name": "Postik Indiranagar",
            "slug": "postik-indiranagar",
            "address_line": "100 Feet Road",
            "city": "Bengaluru",
            "latitude": 12.9784,
            "longitude": 77.6408,
            "opening_hours": _all_week_24h(),
        },
        headers=admin_headers,
    )
    assert create_res.status_code == 201
    kitchen_id = create_res.json()["id"]

    # Duplicate slug -> 409 Conflict
    dup_res = await client.post(
        "/api/v1/admin/kitchens",
        json={
            "name": "Duplicate",
            "slug": "postik-indiranagar",
            "address_line": "100 Feet Road",
            "city": "Bengaluru",
            "latitude": 12.9784,
            "longitude": 77.6408,
        },
        headers=admin_headers,
    )
    assert dup_res.status_code == 409

    # 2. Add delivery zone -> populates cache via /nearby, then zone update invalidates
    zone_res = await client.post(
        f"/api/v1/admin/kitchens/{kitchen_id}/zones",
        json={
            "name": "Inner 3km",
            "radius_km": 3.0,
            "priority": 10,
            "delivery_fee_cents": 2500,
        },
        headers=admin_headers,
    )
    assert zone_res.status_code == 201
    zone_id = zone_res.json()["id"]

    nearby1 = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers=admin_headers,
    )
    assert nearby1.status_code == 200
    assert nearby1.json()["kitchens"][0]["delivery_fee_cents"] == 2500
    assert await test_redis.get(KITCHENS_CACHE_KEY) is not None

    # Update zone fee -> cache invalidated -> /nearby sees new fee
    patch_zone = await client.patch(
        f"/api/v1/admin/zones/{zone_id}",
        json={"delivery_fee_cents": 1500},
        headers=admin_headers,
    )
    assert patch_zone.status_code == 200
    assert await test_redis.get(KITCHENS_CACHE_KEY) is None

    nearby2 = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers=admin_headers,
    )
    assert nearby2.json()["kitchens"][0]["delivery_fee_cents"] == 1500

    # Assign user as kitchen_staff -> verify /admin/users/{id}/role
    role_res = await client.patch(
        f"/api/v1/admin/users/{staff_id}/role",
        json={"role": "kitchen_staff", "kitchen_id": kitchen_id},
        headers=admin_headers,
    )
    assert role_res.status_code == 200
    assert role_res.json()["role"] == "kitchen_staff"
    assert role_res.json()["kitchen_id"] == kitchen_id

    # Delete zone -> 204 & nearby becomes empty
    del_res = await client.delete(f"/api/v1/admin/zones/{zone_id}", headers=admin_headers)
    assert del_res.status_code == 204
    nearby3 = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers=admin_headers,
    )
    assert nearby3.json()["total"] == 0


@pytest.mark.asyncio
async def test_kitchen_staff_scoped_ops_and_status_toggle(
    client: AsyncClient, test_db: AsyncSession, test_redis: Redis
):
    kitchen_a = Kitchen(
        name="Postik A",
        slug="postik-a",
        address_line="Road A",
        city="Bengaluru",
        latitude=12.9784,
        longitude=77.6408,
        opening_hours=_all_week_24h(),
    )
    kitchen_b = Kitchen(
        name="Postik B",
        slug="postik-b",
        address_line="Road B",
        city="Bengaluru",
        latitude=12.9352,
        longitude=77.6245,
        opening_hours=_all_week_24h(),
    )
    test_db.add_all([kitchen_a, kitchen_b])
    await test_db.flush()

    staff_a = User(
        phone="+919800000020",
        name="Staff A",
        role=UserRole.KITCHEN_STAFF.value,
        kitchen_id=kitchen_a.id,
    )
    test_db.add(staff_a)
    await test_db.commit()
    await test_db.refresh(staff_a)
    kitchen_a_id = kitchen_a.id
    kitchen_b_id = kitchen_b.id

    staff_headers = _auth_headers(staff_a)

    # Own kitchen fetch succeeds
    get_res = await client.get("/api/v1/ops/kitchen", headers=staff_headers)
    assert get_res.status_code == 200
    assert get_res.json()["id"] == str(kitchen_a_id)

    # Attempting to inspect or modify another kitchen -> 403
    forbidden_res = await client.get(
        "/api/v1/ops/kitchen",
        params={"kitchen_id": str(kitchen_b_id)},
        headers=staff_headers,
    )
    assert forbidden_res.status_code == 403

    # Toggle is_accepting_orders -> False and prep_time_minutes -> 35
    patch_res = await client.patch(
        "/api/v1/ops/kitchen/status",
        json={"is_accepting_orders": False, "prep_time_minutes": 35},
        headers=staff_headers,
    )
    assert patch_res.status_code == 200
    data = patch_res.json()
    assert data["is_accepting_orders"] is False
    assert data["prep_time_minutes"] == 35
    assert data["status_reason"] == "PAUSED"
    assert await test_redis.get(KITCHENS_CACHE_KEY) is None
