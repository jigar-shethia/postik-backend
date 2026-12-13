"""
Development Seed Script for Cloud Kitchens, Zones & Staff Accounts
==================================================================
Idempotent seeder for local development and manual API/mobile testing.

Usage:
    python -m app.db.seed_kitchens
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import async_session_maker
from app.models.kitchen import DeliveryZone, Kitchen
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)


def _standard_hours() -> Dict[str, List[Dict[str, str]]]:
    return {
        day: [
            {"open": "11:00", "close": "15:30"},
            {"open": "18:30", "close": "23:30"},
        ]
        for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    }


SEED_KITCHENS: Tuple[Dict[str, Any], ...] = (
    {
        "name": "Postik Indiranagar",
        "slug": "postik-indiranagar",
        "description": "Central cloud kitchen serving Indiranagar and Domlur.",
        "phone": "+918040001001",
        "address_line": "100 Feet Road, HAL 2nd Stage, Indiranagar",
        "city": "Bengaluru",
        "postal_code": "560038",
        "latitude": 12.9784,
        "longitude": 77.6408,
        "timezone": "Asia/Kolkata",
        "currency": "INR",
        "opening_hours": _standard_hours(),
        "prep_time_minutes": 20,
        "zones": (
            {
                "name": "Inner 3km",
                "radius_km": 3.0,
                "priority": 10,
                "min_order_amount_cents": 14900,
                "delivery_fee_cents": 2500,
                "free_delivery_threshold_cents": 49900,
                "estimated_delivery_minutes": 15,
            },
            {
                "name": "Outer 6km",
                "radius_km": 6.0,
                "priority": 5,
                "min_order_amount_cents": 24900,
                "delivery_fee_cents": 4500,
                "free_delivery_threshold_cents": 79900,
                "estimated_delivery_minutes": 25,
            },
        ),
    },
    {
        "name": "Postik Koramangala",
        "slug": "postik-koramangala",
        "description": "South-east cloud kitchen serving Koramangala and BTM.",
        "phone": "+918040001002",
        "address_line": "80 Feet Road, 4th Block, Koramangala",
        "city": "Bengaluru",
        "postal_code": "560034",
        "latitude": 12.9352,
        "longitude": 77.6245,
        "timezone": "Asia/Kolkata",
        "currency": "INR",
        "opening_hours": _standard_hours(),
        "prep_time_minutes": 20,
        "zones": (
            {
                "name": "Inner 3km",
                "radius_km": 3.0,
                "priority": 10,
                "min_order_amount_cents": 14900,
                "delivery_fee_cents": 2500,
                "free_delivery_threshold_cents": 49900,
                "estimated_delivery_minutes": 15,
            },
            {
                "name": "Outer 6km",
                "radius_km": 6.0,
                "priority": 5,
                "min_order_amount_cents": 24900,
                "delivery_fee_cents": 4500,
                "free_delivery_threshold_cents": 79900,
                "estimated_delivery_minutes": 25,
            },
        ),
    },
    {
        "name": "Postik HSR Layout",
        "slug": "postik-hsr",
        "description": "HSR Sector 2 kitchen serving HSR and Bellandur.",
        "phone": "+918040001003",
        "address_line": "27th Main Road, Sector 1, HSR Layout",
        "city": "Bengaluru",
        "postal_code": "560102",
        "latitude": 12.9121,
        "longitude": 77.6446,
        "timezone": "Asia/Kolkata",
        "currency": "INR",
        "opening_hours": _standard_hours(),
        "prep_time_minutes": 18,
        "zones": (
            {
                "name": "HSR 4km",
                "radius_km": 4.0,
                "priority": 10,
                "min_order_amount_cents": 19900,
                "delivery_fee_cents": 3000,
                "free_delivery_threshold_cents": 59900,
                "estimated_delivery_minutes": 18,
            },
        ),
    },
)


@dataclass(frozen=True)
class SeedSummary:
    kitchens_created: int
    zones_created: int
    users_created: int


async def seed_kitchens(db: AsyncSession) -> SeedSummary:
    """Insert sample kitchens, delivery zones, and operator/admin users idempotently."""
    kitchens_created = 0
    zones_created = 0
    users_created = 0
    slug_to_kitchen: Dict[str, Kitchen] = {}

    for entry in SEED_KITCHENS:
        kitchen = (
            await db.execute(select(Kitchen).where(Kitchen.slug == entry["slug"]))
        ).scalar_one_or_none()

        if kitchen is None:
            kitchen = Kitchen(
                name=entry["name"],
                slug=entry["slug"],
                description=entry["description"],
                phone=entry["phone"],
                address_line=entry["address_line"],
                city=entry["city"],
                postal_code=entry["postal_code"],
                latitude=entry["latitude"],
                longitude=entry["longitude"],
                timezone=entry["timezone"],
                currency=entry["currency"],
                opening_hours=entry["opening_hours"],
                prep_time_minutes=entry["prep_time_minutes"],
            )
            db.add(kitchen)
            await db.flush()
            kitchens_created += 1

        slug_to_kitchen[kitchen.slug] = kitchen

        for zone_data in entry["zones"]:
            existing_zone = (
                await db.execute(
                    select(DeliveryZone).where(
                        DeliveryZone.kitchen_id == kitchen.id,
                        DeliveryZone.name == zone_data["name"],
                    )
                )
            ).scalar_one_or_none()
            if existing_zone is None:
                db.add(DeliveryZone(kitchen_id=kitchen.id, **zone_data))
                zones_created += 1

    seed_users = (
        {
            "phone": "+919900000001",
            "name": "Postik Admin",
            "role": UserRole.ADMIN.value,
            "kitchen_id": None,
        },
        {
            "phone": "+919900000002",
            "name": "Indiranagar Kitchen Lead",
            "role": UserRole.KITCHEN_STAFF.value,
            "kitchen_id": slug_to_kitchen["postik-indiranagar"].id,
        },
        {
            "phone": "+919900000003",
            "name": "Koramangala Kitchen Lead",
            "role": UserRole.KITCHEN_STAFF.value,
            "kitchen_id": slug_to_kitchen["postik-koramangala"].id,
        },
    )

    for user_data in seed_users:
        existing_user = (
            await db.execute(select(User).where(User.phone == user_data["phone"]))
        ).scalar_one_or_none()
        if existing_user is None:
            db.add(User(**user_data))
            users_created += 1

    await db.commit()
    return SeedSummary(
        kitchens_created=kitchens_created,
        zones_created=zones_created,
        users_created=users_created,
    )


async def _main() -> None:
    async with async_session_maker() as session:
        summary = await seed_kitchens(session)
        print(
            f"Seed complete: {summary.kitchens_created} kitchens, "
            f"{summary.zones_created} zones, {summary.users_created} users created."
        )


if __name__ == "__main__":
    asyncio.run(_main())
