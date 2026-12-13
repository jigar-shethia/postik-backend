"""
Admin Kitchen, Zone & Role Management Endpoints (`/api/v1/admin/...`)
======================================================================
Protected by `get_current_admin`. Every kitchen or delivery zone mutation
immediately invalidates the Redis active-kitchens cache.
"""

from __future__ import annotations

import uuid
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import RedisDep, SessionDep, get_current_admin
from app.models.kitchen import DeliveryZone, Kitchen
from app.models.user import User, UserRole
from app.schemas.auth import UserResponse, UserRoleUpdate
from app.schemas.kitchen import (
    DeliveryZoneCreate,
    DeliveryZoneSummary,
    DeliveryZoneUpdate,
    KitchenCreate,
    KitchenDetailResponse,
    KitchenUpdate,
    OpeningHoursWindow,
)
from app.services.kitchen_cache import invalidate_kitchen_cache
from app.services.kitchen_presenter import build_kitchen_detail_response

router = APIRouter(dependencies=[Depends(get_current_admin)])


def _serialize_opening_hours(
    hours: Dict[str, List[OpeningHoursWindow]],
) -> Dict[str, List[Dict[str, str]]]:
    return {
        day: [w.model_dump() for w in windows]
        for day, windows in hours.items()
    }


async def _get_kitchen_or_404(db: SessionDep, kitchen_id: uuid.UUID) -> Kitchen:
    stmt = (
        select(Kitchen)
        .options(selectinload(Kitchen.delivery_zones))
        .where(Kitchen.id == kitchen_id)
    )
    kitchen = (await db.execute(stmt)).scalar_one_or_none()
    if kitchen is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kitchen not found.",
        )
    return kitchen


async def _get_zone_or_404(db: SessionDep, zone_id: uuid.UUID) -> DeliveryZone:
    zone = (
        await db.execute(select(DeliveryZone).where(DeliveryZone.id == zone_id))
    ).scalar_one_or_none()
    if zone is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Delivery zone not found.",
        )
    return zone


@router.post(
    "/kitchens",
    response_model=KitchenDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new cloud kitchen",
)
async def create_kitchen(
    payload: KitchenCreate,
    db: SessionDep,
    redis: RedisDep,
) -> KitchenDetailResponse:
    """Onboard a new cloud kitchen location."""
    existing = (
        await db.execute(select(Kitchen).where(Kitchen.slug == payload.slug))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Kitchen slug '{payload.slug}' already exists.",
        )

    kitchen = Kitchen(
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        phone=payload.phone,
        address_line=payload.address_line,
        city=payload.city,
        postal_code=payload.postal_code,
        latitude=payload.latitude,
        longitude=payload.longitude,
        timezone=payload.timezone,
        currency=payload.currency,
        opening_hours=_serialize_opening_hours(payload.opening_hours),
        prep_time_minutes=payload.prep_time_minutes,
        is_accepting_orders=payload.is_accepting_orders,
        is_active=payload.is_active,
    )
    db.add(kitchen)
    await db.commit()
    await db.refresh(kitchen)
    await invalidate_kitchen_cache(redis)

    return build_kitchen_detail_response(kitchen, include_inactive_zones=True)


@router.patch(
    "/kitchens/{kitchen_id}",
    response_model=KitchenDetailResponse,
    summary="Update a cloud kitchen",
)
async def update_kitchen(
    kitchen_id: uuid.UUID,
    payload: KitchenUpdate,
    db: SessionDep,
    redis: RedisDep,
) -> KitchenDetailResponse:
    """Partially update cloud kitchen metadata, hours, prep time, or flags."""
    kitchen = await _get_kitchen_or_404(db, kitchen_id)
    updates = payload.model_dump(exclude_unset=True)

    if "opening_hours" in updates and payload.opening_hours is not None:
        updates["opening_hours"] = _serialize_opening_hours(payload.opening_hours)

    for field, value in updates.items():
        setattr(kitchen, field, value)

    await db.commit()
    await db.refresh(kitchen)
    await invalidate_kitchen_cache(redis)

    return build_kitchen_detail_response(kitchen, include_inactive_zones=True)


@router.post(
    "/kitchens/{kitchen_id}/zones",
    response_model=DeliveryZoneSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Add a delivery zone to a cloud kitchen",
)
async def create_delivery_zone(
    kitchen_id: uuid.UUID,
    payload: DeliveryZoneCreate,
    db: SessionDep,
    redis: RedisDep,
) -> DeliveryZoneSummary:
    """Create a new radius-based delivery zone under a kitchen."""
    await _get_kitchen_or_404(db, kitchen_id)

    zone = DeliveryZone(
        kitchen_id=kitchen_id,
        name=payload.name,
        radius_km=payload.radius_km,
        priority=payload.priority,
        min_order_amount_cents=payload.min_order_amount_cents,
        delivery_fee_cents=payload.delivery_fee_cents,
        free_delivery_threshold_cents=payload.free_delivery_threshold_cents,
        estimated_delivery_minutes=payload.estimated_delivery_minutes,
        is_active=payload.is_active,
    )
    db.add(zone)
    await db.commit()
    await db.refresh(zone)
    await invalidate_kitchen_cache(redis)

    return DeliveryZoneSummary.model_validate(zone)


@router.patch(
    "/zones/{zone_id}",
    response_model=DeliveryZoneSummary,
    summary="Update a delivery zone",
)
async def update_delivery_zone(
    zone_id: uuid.UUID,
    payload: DeliveryZoneUpdate,
    db: SessionDep,
    redis: RedisDep,
) -> DeliveryZoneSummary:
    """Update delivery zone radius, fees, priority, ETA, or active status."""
    zone = await _get_zone_or_404(db, zone_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(zone, field, value)

    await db.commit()
    await db.refresh(zone)
    await invalidate_kitchen_cache(redis)

    return DeliveryZoneSummary.model_validate(zone)


@router.delete(
    "/zones/{zone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a delivery zone",
)
async def delete_delivery_zone(
    zone_id: uuid.UUID,
    db: SessionDep,
    redis: RedisDep,
) -> Response:
    """Remove a delivery zone and invalidate cached kitchens."""
    zone = await _get_zone_or_404(db, zone_id)
    await db.delete(zone)
    await db.commit()
    await invalidate_kitchen_cache(redis)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/users/{user_id}/role",
    response_model=UserResponse,
    summary="Assign user role and optional kitchen",
)
async def update_user_role(
    user_id: uuid.UUID,
    payload: UserRoleUpdate,
    db: SessionDep,
) -> UserResponse:
    """Assign `customer`, `kitchen_staff` (requires valid `kitchen_id`), or `admin`."""
    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    if payload.role == UserRole.KITCHEN_STAFF.value:
        if payload.kitchen_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="kitchen_id is required when assigning kitchen_staff role.",
            )
        await _get_kitchen_or_404(db, payload.kitchen_id)
        user.kitchen_id = payload.kitchen_id
    else:
        user.kitchen_id = None

    user.role = payload.role
    await db.commit()
    await db.refresh(user)
    return UserResponse.model_validate(user)
