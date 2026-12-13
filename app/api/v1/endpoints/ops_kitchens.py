"""
Kitchen Operator Endpoints (`/api/v1/ops/...`)
============================================
Scoped endpoints for `kitchen_staff` (locked to their assigned `kitchen_id`)
and `admin` users to view kitchen status and toggle order acceptance or prep time.
"""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentKitchenStaffDep, RedisDep, SessionDep
from app.models.kitchen import Kitchen
from app.models.user import User, UserRole
from app.schemas.kitchen import KitchenDetailResponse, KitchenStatusUpdate
from app.services.kitchen_cache import invalidate_kitchen_cache
from app.services.kitchen_presenter import build_kitchen_detail_response

router = APIRouter()


def _resolve_target_kitchen_id(
    current_user: User,
    requested_kitchen_id: Optional[uuid.UUID],
) -> uuid.UUID:
    """Ensure kitchen staff can only operate on their own assigned kitchen."""
    if current_user.role == UserRole.KITCHEN_STAFF.value:
        if requested_kitchen_id is not None and requested_kitchen_id != current_user.kitchen_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot access or modify a different cloud kitchen.",
            )
        assert current_user.kitchen_id is not None
        return current_user.kitchen_id

    target = requested_kitchen_id or current_user.kitchen_id
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="kitchen_id query parameter is required for admin without an assigned kitchen.",
        )
    return target


async def _load_kitchen_or_404(db: SessionDep, kitchen_id: uuid.UUID) -> Kitchen:
    stmt = (
        select(Kitchen)
        .options(selectinload(Kitchen.delivery_zones))
        .where(Kitchen.id == kitchen_id)
    )
    kitchen = (await db.execute(stmt)).scalar_one_or_none()
    if kitchen is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assigned kitchen not found.",
        )
    return kitchen


@router.get(
    "/kitchen",
    response_model=KitchenDetailResponse,
    summary="Get assigned cloud kitchen details for operator",
)
async def get_operator_kitchen(
    current_user: CurrentKitchenStaffDep,
    db: SessionDep,
    kitchen_id: Optional[uuid.UUID] = Query(default=None),
) -> KitchenDetailResponse:
    """Return the operator's assigned kitchen details and zones."""
    target_id = _resolve_target_kitchen_id(current_user, kitchen_id)
    kitchen = await _load_kitchen_or_404(db, target_id)
    return build_kitchen_detail_response(kitchen, include_inactive_zones=True)


@router.patch(
    "/kitchen/status",
    response_model=KitchenDetailResponse,
    summary="Pause/resume orders or adjust prep time",
)
async def update_operator_kitchen_status(
    payload: KitchenStatusUpdate,
    current_user: CurrentKitchenStaffDep,
    db: SessionDep,
    redis: RedisDep,
    kitchen_id: Optional[uuid.UUID] = Query(default=None),
) -> KitchenDetailResponse:
    """
    Allow kitchen staff to toggle `is_accepting_orders` or update `prep_time_minutes`
    for their assigned kitchen, immediately invalidating the Redis kitchen cache.
    """
    target_id = _resolve_target_kitchen_id(current_user, kitchen_id)
    kitchen = await _load_kitchen_or_404(db, target_id)

    if payload.is_accepting_orders is not None:
        kitchen.is_accepting_orders = payload.is_accepting_orders
    if payload.prep_time_minutes is not None:
        kitchen.prep_time_minutes = payload.prep_time_minutes

    await db.commit()
    await db.refresh(kitchen)
    await invalidate_kitchen_cache(redis)

    return build_kitchen_detail_response(kitchen, include_inactive_zones=True)
