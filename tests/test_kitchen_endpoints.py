"""
STORY-04 Integration Tests: Authenticated Kitchen Discovery & Serviceability
============================================================================
"""

import datetime
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.kitchen import DeliveryZone, Kitchen
from app.models.user import User


def _all_week_24h() -> dict:
    return {
        day: [{"open": "00:00", "close": "24:00"}]
        for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    }


async def _create_auth_headers(test_db: AsyncSession) -> dict:
    user = User(phone="+919876543299", name="Discovery Tester")
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    token = create_access_token(str(user.id))
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_kitchen_endpoints_require_authentication(client: AsyncClient):
    fake_id = uuid.uuid4()
    res_nearby = await client.get("/api/v1/kitchens/nearby", params={"lat": 12.9784, "lng": 77.6408})
    res_detail = await client.get(f"/api/v1/kitchens/{fake_id}")
    res_service = await client.get(
        f"/api/v1/kitchens/{fake_id}/serviceability",
        params={"lat": 12.9784, "lng": 77.6408},
    )

    assert res_nearby.status_code in (401, 403)
    assert res_detail.status_code in (401, 403)
    assert res_service.status_code in (401, 403)

    bad_auth = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert bad_auth.status_code == 401


@pytest.mark.asyncio
async def test_nearby_kitchens_filtering_sorting_and_include_closed(
    client: AsyncClient, test_db: AsyncSession
):
    headers = await _create_auth_headers(test_db)

    # 1. Open & close by (~0 km from user at Indiranagar)
    k_open_near = Kitchen(
        name="Postik Indiranagar",
        slug="postik-indiranagar",
        address_line="100 Feet Road",
        city="Bengaluru",
        latitude=12.9784,
        longitude=77.6408,
        opening_hours=_all_week_24h(),
        prep_time_minutes=15,
        is_accepting_orders=True,
        is_active=True,
    )
    k_open_near.delivery_zones = [
        DeliveryZone(
            name="Inner 3km",
            radius_km=3.0,
            priority=10,
            min_order_amount_cents=14900,
            delivery_fee_cents=2000,
            estimated_delivery_minutes=10,
        ),
        DeliveryZone(
            name="Outer 6km",
            radius_km=6.0,
            priority=5,
            min_order_amount_cents=24900,
            delivery_fee_cents=4000,
            estimated_delivery_minutes=20,
        ),
    ]

    # 2. Paused kitchen ~5.1 km away (Koramangala, 6km zone covers Indiranagar)
    k_paused = Kitchen(
        name="Postik Koramangala",
        slug="postik-koramangala",
        address_line="80 Feet Road",
        city="Bengaluru",
        latitude=12.9352,
        longitude=77.6245,
        opening_hours=_all_week_24h(),
        prep_time_minutes=20,
        is_accepting_orders=False,
        is_active=True,
    )
    k_paused.delivery_zones = [
        DeliveryZone(
            name="Wide 6km",
            radius_km=6.0,
            priority=5,
            delivery_fee_cents=3500,
            estimated_delivery_minutes=20,
        )
    ]

    # 3. Far out-of-range kitchen (~15 km away, 3km radius)
    k_far = Kitchen(
        name="Postik Yelahanka",
        slug="postik-yelahanka",
        address_line="BB Road",
        city="Bengaluru",
        latitude=13.1007,
        longitude=77.5963,
        opening_hours=_all_week_24h(),
    )
    k_far.delivery_zones = [DeliveryZone(name="Local 3km", radius_km=3.0)]

    # 4. Inactive (soft-deleted) kitchen right next door
    k_inactive = Kitchen(
        name="Postik Closed Permanently",
        slug="postik-inactive",
        address_line="12th Main",
        city="Bengaluru",
        latitude=12.9785,
        longitude=77.6409,
        opening_hours=_all_week_24h(),
        is_active=False,
    )
    k_inactive.delivery_zones = [DeliveryZone(name="Local 3km", radius_km=3.0)]

    test_db.add_all([k_open_near, k_paused, k_far, k_inactive])
    await test_db.commit()

    # Default include_closed=False -> only open serviceable kitchen
    res = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert len(body["kitchens"]) == 1
    first = body["kitchens"][0]
    assert first["slug"] == "postik-indiranagar"
    assert first["matched_zone_name"] == "Inner 3km"
    assert first["delivery_fee_cents"] == 2000
    assert first["eta_minutes"] == 25
    assert first["is_open"] is True

    # include_closed=True -> includes paused kitchen sorted after open kitchen
    res_all = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408, "include_closed": "true"},
        headers=headers,
    )
    assert res_all.status_code == 200
    body_all = res_all.json()
    assert body_all["total"] == 2
    assert [k["slug"] for k in body_all["kitchens"]] == [
        "postik-indiranagar",
        "postik-koramangala",
    ]
    assert body_all["kitchens"][1]["status_reason"] == "PAUSED"


@pytest.mark.asyncio
async def test_kitchen_detail_and_serviceability_endpoints(
    client: AsyncClient, test_db: AsyncSession
):
    headers = await _create_auth_headers(test_db)

    kitchen = Kitchen(
        name="Postik HSR",
        slug="postik-hsr",
        address_line="27th Main, HSR Layout",
        city="Bengaluru",
        latitude=12.9121,
        longitude=77.6446,
        opening_hours=_all_week_24h(),
        prep_time_minutes=20,
    )
    kitchen.delivery_zones = [
        DeliveryZone(
            name="HSR 4km",
            radius_km=4.0,
            priority=5,
            min_order_amount_cents=19900,
            delivery_fee_cents=3000,
            estimated_delivery_minutes=15,
        )
    ]
    test_db.add(kitchen)
    await test_db.commit()
    await test_db.refresh(kitchen)
    kitchen_id = kitchen.id

    # Detail without coordinates
    res_detail = await client.get(f"/api/v1/kitchens/{kitchen_id}", headers=headers)
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["slug"] == "postik-hsr"
    assert len(detail["delivery_zones"]) == 1
    assert detail["serviceability"] is None

    # Detail with only lat -> 422
    res_half = await client.get(
        f"/api/v1/kitchens/{kitchen_id}",
        params={"lat": 12.9121},
        headers=headers,
    )
    assert res_half.status_code == 422

    # Serviceability in range
    res_in = await client.get(
        f"/api/v1/kitchens/{kitchen_id}/serviceability",
        params={"lat": 12.9200, "lng": 77.6450},
        headers=headers,
    )
    assert res_in.status_code == 200
    in_data = res_in.json()
    assert in_data["is_serviceable"] is True
    assert in_data["eta_minutes"] == 35
    assert in_data["matched_zone"]["name"] == "HSR 4km"

    # Serviceability out of range
    res_out = await client.get(
        f"/api/v1/kitchens/{kitchen_id}/serviceability",
        params={"lat": 13.1000, "lng": 77.6450},
        headers=headers,
    )
    assert res_out.status_code == 200
    out_data = res_out.json()
    assert out_data["is_serviceable"] is False
    assert out_data["matched_zone"] is None
    assert out_data["eta_minutes"] is None

    # Unknown kitchen -> 404
    res_missing = await client.get(f"/api/v1/kitchens/{uuid.uuid4()}", headers=headers)
    assert res_missing.status_code == 404
