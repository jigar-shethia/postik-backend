"""
STORY-07 Tests: Idempotent Dev Kitchen Seeder
=============================================
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed_kitchens import seed_kitchens
from app.models.kitchen import DeliveryZone, Kitchen
from app.models.user import User, UserRole


@pytest.mark.asyncio
async def test_seed_kitchens_creates_expected_records_and_is_idempotent(
    test_db: AsyncSession,
):
    first = await seed_kitchens(test_db)
    assert first.kitchens_created == 3
    assert first.zones_created == 5
    assert first.users_created == 3

    # Running a second time creates nothing duplicate
    second = await seed_kitchens(test_db)
    assert second.kitchens_created == 0
    assert second.zones_created == 0
    assert second.users_created == 0

    kitchens = (await test_db.scalars(select(Kitchen))).all()
    zones = (await test_db.scalars(select(DeliveryZone))).all()
    staff = (
        await test_db.scalars(
            select(User).where(User.role == UserRole.KITCHEN_STAFF.value)
        )
    ).all()

    assert len(kitchens) == 3
    assert len(zones) == 5
    assert len(staff) == 2
    assert all(member.kitchen_id is not None for member in staff)
