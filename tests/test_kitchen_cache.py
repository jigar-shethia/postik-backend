"""
STORY-05 Tests: Redis Read-Through Caching & Invalidation
=========================================================
"""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.kitchen import DeliveryZone, Kitchen
from app.models.user import User
from app.services.kitchen_cache import (
    KITCHENS_CACHE_KEY,
    KITCHENS_CACHE_TTL_SECONDS,
    invalidate_kitchen_cache,
)


def _all_week_24h() -> dict:
    return {
        day: [{"open": "00:00", "close": "24:00"}]
        for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    }


async def _create_auth_headers(test_db: AsyncSession) -> dict:
    user = User(phone="+919876543288", name="Cache Tester")
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.mark.asyncio
async def test_nearby_populates_cache_hits_redis_and_invalidates(
    client: AsyncClient, test_db: AsyncSession, test_redis: Redis
):
    headers = await _create_auth_headers(test_db)

    kitchen = Kitchen(
        name="Postik Indiranagar",
        slug="postik-indiranagar",
        address_line="100 Feet Road",
        city="Bengaluru",
        latitude=12.9784,
        longitude=77.6408,
        opening_hours=_all_week_24h(),
        is_accepting_orders=True,
    )
    kitchen.delivery_zones = [
        DeliveryZone(name="Inner 3km", radius_km=3.0, delivery_fee_cents=2000)
    ]
    test_db.add(kitchen)
    await test_db.commit()
    await test_db.refresh(kitchen)
    kitchen_id = kitchen.id

    assert await test_redis.get(KITCHENS_CACHE_KEY) is None

    # First call populates Redis
    res1 = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers=headers,
    )
    assert res1.status_code == 200
    assert res1.json()["total"] == 1
    assert await test_redis.get(KITCHENS_CACHE_KEY) is not None
    ttl = await test_redis.ttl(KITCHENS_CACHE_KEY)
    assert 0 < ttl <= KITCHENS_CACHE_TTL_SECONDS

    # Subsequent calls must read from Redis without querying DB
    with patch(
        "app.services.kitchen_cache._load_active_kitchens_from_db",
        new_callable=AsyncMock,
    ) as mock_db_load:
        res2 = await client.get(
            "/api/v1/kitchens/nearby",
            params={"lat": 12.9784, "lng": 77.6408},
            headers=headers,
        )
        res_detail = await client.get(f"/api/v1/kitchens/{kitchen_id}", headers=headers)
        assert res2.status_code == 200
        assert res_detail.status_code == 200
        mock_db_load.assert_not_called()

    # Mutate kitchen in DB + invalidate cache -> immediately visible
    kitchen.is_accepting_orders = False
    await test_db.commit()
    await invalidate_kitchen_cache(test_redis)
    assert await test_redis.get(KITCHENS_CACHE_KEY) is None

    res3 = await client.get(
        "/api/v1/kitchens/nearby",
        params={"lat": 12.9784, "lng": 77.6408},
        headers=headers,
    )
    assert res3.status_code == 200
    assert res3.json()["total"] == 0


@pytest.mark.asyncio
async def test_cache_falls_back_gracefully_on_redis_error(
    client: AsyncClient, test_db: AsyncSession, test_redis: Redis
):
    headers = await _create_auth_headers(test_db)

    kitchen = Kitchen(
        name="Postik Fallback",
        slug="postik-fallback",
        address_line="MG Road",
        city="Bengaluru",
        latitude=12.9716,
        longitude=77.5946,
        opening_hours=_all_week_24h(),
    )
    kitchen.delivery_zones = [DeliveryZone(name="Local 4km", radius_km=4.0)]
    test_db.add(kitchen)
    await test_db.commit()

    with patch.object(test_redis, "get", side_effect=RedisError("Redis down")), patch.object(
        test_redis, "set", side_effect=RedisError("Redis down")
    ):
        res = await client.get(
            "/api/v1/kitchens/nearby",
            params={"lat": 12.9716, "lng": 77.5946},
            headers=headers,
        )
        assert res.status_code == 200
        assert res.json()["total"] == 1
