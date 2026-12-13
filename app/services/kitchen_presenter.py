"""
Kitchen Response Presenter Helpers
==================================
Shared serialization helpers converting ORM `Kitchen` / `CachedKitchen` instances
into `KitchenDetailResponse` and `ServiceabilityCheckResponse` DTOs.
"""

from __future__ import annotations

from typing import List, Optional, Union

from app.models.kitchen import DeliveryZone, Kitchen
from app.schemas.kitchen import (
    DeliveryZoneSummary,
    KitchenDetailResponse,
    OpeningHoursWindow,
    ServiceabilityCheckResponse,
)
from app.services.kitchen_cache import CachedDeliveryZone, CachedKitchen
from app.services.kitchen_service import (
    KitchenStatusResult,
    calculate_eta_minutes,
    evaluate_kitchen_status,
    haversine_distance_km,
    match_delivery_zone,
)

KitchenLike = Union[Kitchen, CachedKitchen]
ZoneLike = Union[DeliveryZone, CachedDeliveryZone]


def active_sorted_zones(kitchen: KitchenLike) -> List[ZoneLike]:
    """Return active delivery zones sorted by priority desc, then radius asc."""
    return sorted(
        (z for z in kitchen.delivery_zones if z.is_active),
        key=lambda z: (-z.priority, z.radius_km),
    )


def build_serviceability_response(
    kitchen: KitchenLike,
    lat: float,
    lng: float,
    status_result: KitchenStatusResult,
) -> ServiceabilityCheckResponse:
    """Compute distance, matched zone, and ETA for a kitchen + coordinate."""
    distance_km = round(
        haversine_distance_km(lat, lng, kitchen.latitude, kitchen.longitude),
        2,
    )
    matched_zone = match_delivery_zone(distance_km, kitchen.delivery_zones)
    if matched_zone is None:
        return ServiceabilityCheckResponse(
            kitchen_id=kitchen.id,
            is_serviceable=False,
            is_open=status_result.is_open,
            status_reason=status_result.status_reason,
            next_open_at=status_result.next_open_at,
            distance_km=distance_km,
            eta_minutes=None,
            matched_zone=None,
        )

    return ServiceabilityCheckResponse(
        kitchen_id=kitchen.id,
        is_serviceable=True,
        is_open=status_result.is_open,
        status_reason=status_result.status_reason,
        next_open_at=status_result.next_open_at,
        distance_km=distance_km,
        eta_minutes=calculate_eta_minutes(kitchen, matched_zone),
        matched_zone=DeliveryZoneSummary.model_validate(matched_zone),
    )


def build_kitchen_detail_response(
    kitchen: KitchenLike,
    *,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    include_inactive_zones: bool = False,
) -> KitchenDetailResponse:
    """Build a `KitchenDetailResponse` from an ORM or cached kitchen."""
    status_result = evaluate_kitchen_status(kitchen)

    serviceability: Optional[ServiceabilityCheckResponse] = None
    if lat is not None and lng is not None:
        serviceability = build_serviceability_response(kitchen, lat, lng, status_result)

    normalized_hours = {
        day: [OpeningHoursWindow.model_validate(w) for w in windows]
        for day, windows in (kitchen.opening_hours or {}).items()
    }

    zones = (
        sorted(kitchen.delivery_zones, key=lambda z: (-z.priority, z.radius_km))
        if include_inactive_zones
        else active_sorted_zones(kitchen)
    )

    return KitchenDetailResponse(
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
        opening_hours=normalized_hours,
        prep_time_minutes=kitchen.prep_time_minutes,
        is_accepting_orders=kitchen.is_accepting_orders,
        is_active=kitchen.is_active,
        is_open=status_result.is_open,
        status_reason=status_result.status_reason,
        next_open_at=status_result.next_open_at,
        delivery_zones=[DeliveryZoneSummary.model_validate(z) for z in zones],
        serviceability=serviceability,
    )
