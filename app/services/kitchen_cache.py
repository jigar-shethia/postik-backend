"""
Redis Read-Through Cache for Cloud Kitchens & Delivery Zones
============================================================
Caches active kitchens and their active/inactive delivery zones under a single
JSON snapshot (`kitchens:active:v1`) so high-traffic discovery and serviceability
requests avoid repeated database queries.

Time-dependent open/closed status (`evaluate_kitchen_status`) is still computed
dynamically per request against the cached `opening_hours` and `timezone`.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.kitchen import DeliveryZone, Kitchen

logger = logging.getLogger(__name__)

KITCHENS_CACHE_KEY = "kitchens:active:v1"
KITCHENS_CACHE_TTL_SECONDS = 300


@dataclass(frozen=True)
class CachedDeliveryZone:
    """Immutable cache representation matching DeliveryZone attributes."""

    id: uuid.UUID
    kitchen_id: uuid.UUID
    name: str
    radius_km: float
    priority: int
    min_order_amount_cents: int
    delivery_fee_cents: int
    free_delivery_threshold_cents: Optional[int]
    estimated_delivery_minutes: int
    is_active: bool

    @classmethod
    def from_orm(cls, zone: DeliveryZone) -> "CachedDeliveryZone":
        return cls(
            id=zone.id,
            kitchen_id=zone.kitchen_id,
            name=zone.name,
            radius_km=zone.radius_km,
            priority=zone.priority,
            min_order_amount_cents=zone.min_order_amount_cents,
            delivery_fee_cents=zone.delivery_fee_cents,
            free_delivery_threshold_cents=zone.free_delivery_threshold_cents,
            estimated_delivery_minutes=zone.estimated_delivery_minutes,
            is_active=zone.is_active,
        )

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["id"] = str(self.id)
        data["kitchen_id"] = str(self.kitchen_id)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CachedDeliveryZone":
        return cls(
            id=uuid.UUID(data["id"]),
            kitchen_id=uuid.UUID(data["kitchen_id"]),
            name=data["name"],
            radius_km=float(data["radius_km"]),
            priority=int(data["priority"]),
            min_order_amount_cents=int(data["min_order_amount_cents"]),
            delivery_fee_cents=int(data["delivery_fee_cents"]),
            free_delivery_threshold_cents=(
                int(data["free_delivery_threshold_cents"])
                if data.get("free_delivery_threshold_cents") is not None
                else None
            ),
            estimated_delivery_minutes=int(data["estimated_delivery_minutes"]),
            is_active=bool(data["is_active"]),
        )


@dataclass(frozen=True)
class CachedKitchen:
    """Immutable cache representation matching Kitchen attributes."""

    id: uuid.UUID
    name: str
    slug: str
    description: Optional[str]
    phone: Optional[str]
    address_line: str
    city: str
    postal_code: Optional[str]
    latitude: float
    longitude: float
    timezone: str
    currency: str
    opening_hours: Dict[str, Any]
    prep_time_minutes: int
    is_accepting_orders: bool
    is_active: bool
    delivery_zones: List[CachedDeliveryZone]

    @classmethod
    def from_orm(cls, kitchen: Kitchen) -> "CachedKitchen":
        return cls(
            id=kitchen.id,
            name=kitchen.name,
            slug=kitchen.slug,
            description=kitchen.description,
            phone=kitchen.phone,
            address_line=kitchen.address_line,
            city=kitchen.city,
            postal_code=kitchen.postal_code,
            latitude=kitchen.latitude,
            longitude=kitchen.longitude,
            timezone=kitchen.timezone,
            currency=kitchen.currency,
            opening_hours=kitchen.opening_hours or {},
            prep_time_minutes=kitchen.prep_time_minutes,
            is_accepting_orders=kitchen.is_accepting_orders,
            is_active=kitchen.is_active,
            delivery_zones=[
                CachedDeliveryZone.from_orm(z) for z in kitchen.delivery_zones
            ],
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "slug": self.slug,
            "description": self.description,
            "phone": self.phone,
            "address_line": self.address_line,
            "city": self.city,
            "postal_code": self.postal_code,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "timezone": self.timezone,
            "currency": self.currency,
            "opening_hours": self.opening_hours,
            "prep_time_minutes": self.prep_time_minutes,
            "is_accepting_orders": self.is_accepting_orders,
            "is_active": self.is_active,
            "delivery_zones": [z.to_dict() for z in self.delivery_zones],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CachedKitchen":
        return cls(
            id=uuid.UUID(data["id"]),
            name=data["name"],
            slug=data["slug"],
            description=data.get("description"),
            phone=data.get("phone"),
            address_line=data["address_line"],
            city=data["city"],
            postal_code=data.get("postal_code"),
            latitude=float(data["latitude"]),
            longitude=float(data["longitude"]),
            timezone=data["timezone"],
            currency=data["currency"],
            opening_hours=data.get("opening_hours") or {},
            prep_time_minutes=int(data["prep_time_minutes"]),
            is_accepting_orders=bool(data["is_accepting_orders"]),
            is_active=bool(data["is_active"]),
            delivery_zones=[
                CachedDeliveryZone.from_dict(z) for z in data.get("delivery_zones", [])
            ],
        )


async def _load_active_kitchens_from_db(db: AsyncSession) -> List[CachedKitchen]:
    """Query all active kitchens with their delivery zones from the database."""
    stmt = (
        select(Kitchen)
        .options(selectinload(Kitchen.delivery_zones))
        .where(Kitchen.is_active.is_(True))
    )
    kitchens = (await db.execute(stmt)).scalars().all()
    return [CachedKitchen.from_orm(k) for k in kitchens]


async def get_cached_active_kitchens(
    db: AsyncSession,
    redis: Redis,
) -> List[CachedKitchen]:
    """
    Read active kitchens + zones from Redis; on miss or Redis error, fall back
    to the database and best-effort populate the cache.
    """
    try:
        cached_raw = await redis.get(KITCHENS_CACHE_KEY)
        if cached_raw:
            payload = json.loads(cached_raw)
            if isinstance(payload, list):
                return [CachedKitchen.from_dict(item) for item in payload]
    except (RedisError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Kitchen cache read failed (%s); falling back to DB.", exc)

    kitchens = await _load_active_kitchens_from_db(db)

    try:
        serialized = json.dumps([k.to_dict() for k in kitchens])
        await redis.set(KITCHENS_CACHE_KEY, serialized, ex=KITCHENS_CACHE_TTL_SECONDS)
    except RedisError as exc:
        logger.warning("Kitchen cache write failed (%s).", exc)

    return kitchens


async def get_cached_active_kitchen_by_id(
    db: AsyncSession,
    redis: Redis,
    kitchen_id: uuid.UUID,
) -> Optional[CachedKitchen]:
    """Look up a single active kitchen by UUID via the active-kitchens cache."""
    kitchens = await get_cached_active_kitchens(db, redis)
    for kitchen in kitchens:
        if kitchen.id == kitchen_id:
            return kitchen
    return None


async def invalidate_kitchen_cache(redis: Redis) -> None:
    """Invalidate the cached active kitchens snapshot after mutations."""
    try:
        await redis.delete(KITCHENS_CACHE_KEY)
    except RedisError as exc:
        logger.warning("Kitchen cache invalidation failed (%s).", exc)
