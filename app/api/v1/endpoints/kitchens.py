"""
Cloud Kitchen Discovery & Serviceability Endpoints
==================================================
Authenticated routes for discovering nearby serviceable cloud kitchens,
inspecting kitchen details, and checking coordinate serviceability.
"""

from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import RedisDep, SessionDep, get_current_user
from app.schemas.kitchen import (
    KitchenDetailResponse,
    KitchenSummary,
    NearbyKitchensResponse,
    ServiceabilityCheckResponse,
)
from app.services.kitchen_cache import (
    CachedKitchen,
    get_cached_active_kitchen_by_id,
    get_cached_active_kitchens,
)
from app.services.kitchen_presenter import (
    build_kitchen_detail_response,
    build_serviceability_response,
)
from app.services.kitchen_service import (
    calculate_eta_minutes,
    evaluate_kitchen_status,
    haversine_distance_km,
    match_delivery_zone,
)

router = APIRouter(dependencies=[Depends(get_current_user)])


async def _get_active_kitchen_or_404(
    db: SessionDep,
    redis: RedisDep,
    kitchen_id: uuid.UUID,
) -> CachedKitchen:
    """Fetch an active kitchen from cache/DB or raise HTTP 404."""
    kitchen = await get_cached_active_kitchen_by_id(db, redis, kitchen_id)
    if kitchen is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kitchen not found.",
        )
    return kitchen


@router.get(
    "/nearby",
    response_model=NearbyKitchensResponse,
    summary="Discover nearby serviceable cloud kitchens",
)
async def list_nearby_kitchens(
    db: SessionDep,
    redis: RedisDep,
    lat: float = Query(..., ge=-90.0, le=90.0, description="User latitude"),
    lng: float = Query(..., ge=-180.0, le=180.0, description="User longitude"),
    include_closed: bool = Query(
        default=False,
        description="Include kitchens that are currently closed or paused",
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> NearbyKitchensResponse:
    """
    Return active cloud kitchens whose delivery radius covers `(lat, lng)`,
    sorted with open kitchens first and then by ascending distance.
    """
    kitchens = await get_cached_active_kitchens(db, redis)

    summaries: List[KitchenSummary] = []
    for kitchen in kitchens:
        distance_km = round(
            haversine_distance_km(lat, lng, kitchen.latitude, kitchen.longitude),
            2,
        )
        matched_zone = match_delivery_zone(distance_km, kitchen.delivery_zones)
        if matched_zone is None:
            continue

        status_result = evaluate_kitchen_status(kitchen)
        if not include_closed and not status_result.is_open:
            continue

        summaries.append(
            KitchenSummary(
                id=kitchen.id,
                name=kitchen.name,
                slug=kitchen.slug,
                city=kitchen.city,
                currency=kitchen.currency,
                latitude=kitchen.latitude,
                longitude=kitchen.longitude,
                is_open=status_result.is_open,
                status_reason=status_result.status_reason,
                next_open_at=status_result.next_open_at,
                distance_km=distance_km,
                eta_minutes=calculate_eta_minutes(kitchen, matched_zone),
                matched_zone_id=matched_zone.id,
                matched_zone_name=matched_zone.name,
                delivery_fee_cents=matched_zone.delivery_fee_cents,
                min_order_amount_cents=matched_zone.min_order_amount_cents,
                free_delivery_threshold_cents=matched_zone.free_delivery_threshold_cents,
            )
        )

    summaries.sort(key=lambda item: (not item.is_open, item.distance_km, item.name))
    total = len(summaries)
    paginated = summaries[offset : offset + limit]

    return NearbyKitchensResponse(
        kitchens=paginated,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{kitchen_id}",
    response_model=KitchenDetailResponse,
    summary="Get cloud kitchen details",
)
async def get_kitchen_detail(
    kitchen_id: uuid.UUID,
    db: SessionDep,
    redis: RedisDep,
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
) -> KitchenDetailResponse:
    """
    Return metadata, operating hours, and active delivery zones for a kitchen.
    If both `lat` and `lng` are supplied, includes live serviceability info.
    """
    if (lat is None) != (lng is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Both lat and lng must be provided together.",
        )

    kitchen = await _get_active_kitchen_or_404(db, redis, kitchen_id)
    return build_kitchen_detail_response(kitchen, lat=lat, lng=lng)


@router.get(
    "/{kitchen_id}/serviceability",
    response_model=ServiceabilityCheckResponse,
    summary="Check if a kitchen serves a coordinate",
)
async def check_kitchen_serviceability(
    kitchen_id: uuid.UUID,
    db: SessionDep,
    redis: RedisDep,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
) -> ServiceabilityCheckResponse:
    """
    Verify whether an active cloud kitchen covers `(lat, lng)` and return
    the matched zone, delivery fee, and ETA.
    """
    kitchen = await _get_active_kitchen_or_404(db, redis, kitchen_id)
    status_result = evaluate_kitchen_status(kitchen)
    return build_serviceability_response(kitchen, lat, lng, status_result)
