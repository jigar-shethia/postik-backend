"""
Cloud Kitchen & Delivery Zone Schemas (Pydantic DTOs)
=====================================================
Request validation models and response DTOs for:
- Public kitchen discovery (`KitchenSummary`, `NearbyKitchensResponse`, `KitchenDetailResponse`)
- Serviceability verification (`ServiceabilityCheckResponse`)
- Admin / Ops management (`KitchenCreate`, `KitchenUpdate`, `KitchenStatusUpdate`,
  `DeliveryZoneCreate`, `DeliveryZoneUpdate`)
"""

from __future__ import annotations

import datetime
import uuid
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.auth import E164_PHONE_REGEX
from app.services.kitchen_service import KitchenStatusReason, WEEKDAY_KEYS

HHMM_REGEX = r"^(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)$"
VALID_WEEKDAYS = set(WEEKDAY_KEYS)


def _strip_non_empty(value: str, field_name: str, min_length: int = 1) -> str:
    stripped = value.strip()
    if len(stripped) < min_length:
        raise ValueError(f"{field_name} must contain at least {min_length} non-whitespace characters.")
    return stripped


def _validate_timezone(value: str) -> str:
    stripped = value.strip()
    try:
        ZoneInfo(stripped)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA timezone: {stripped}") from exc
    return stripped


def _validate_opening_hours(
    value: Dict[str, List["OpeningHoursWindow"]],
) -> Dict[str, List["OpeningHoursWindow"]]:
    invalid_keys = set(value.keys()) - VALID_WEEKDAYS
    if invalid_keys:
        raise ValueError(
            f"Invalid weekday keys in opening_hours: {sorted(invalid_keys)}. "
            f"Expected keys from {list(WEEKDAY_KEYS)}."
        )
    return value


class OpeningHoursWindow(BaseModel):
    """Single open/close shift window in 24-hour HH:MM format."""

    open: str = Field(..., pattern=HHMM_REGEX, examples=["10:00"])
    close: str = Field(..., pattern=HHMM_REGEX, examples=["23:00"])

    @model_validator(mode="after")
    def validate_window(self) -> "OpeningHoursWindow":
        if self.open == "24:00":
            raise ValueError("Opening time cannot be 24:00; use 00:00.")
        if self.open == self.close:
            raise ValueError("Opening and closing times cannot be identical.")
        return self


# ==============================================================================
# Delivery Zone Schemas
# ==============================================================================


class DeliveryZoneSummary(BaseModel):
    """Public / Ops representation of a radius-based delivery zone."""

    id: uuid.UUID
    kitchen_id: uuid.UUID
    name: str
    radius_km: float
    priority: int
    min_order_amount_cents: int
    delivery_fee_cents: int
    free_delivery_threshold_cents: Optional[int] = None
    estimated_delivery_minutes: int
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class DeliveryZoneCreate(BaseModel):
    """Admin payload for creating a radius-based delivery zone."""

    name: str = Field(..., min_length=1, max_length=100, examples=["Inner 3km"])
    radius_km: float = Field(..., gt=0, le=200, examples=[3.0])
    priority: int = Field(default=0)
    min_order_amount_cents: int = Field(default=0, ge=0)
    delivery_fee_cents: int = Field(default=0, ge=0)
    free_delivery_threshold_cents: Optional[int] = Field(default=None, ge=0)
    estimated_delivery_minutes: int = Field(default=15, ge=0, le=300)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _strip_non_empty(value, "name", min_length=1)


class DeliveryZoneUpdate(BaseModel):
    """Admin payload for partially updating a delivery zone."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    radius_km: Optional[float] = Field(default=None, gt=0, le=200)
    priority: Optional[int] = None
    min_order_amount_cents: Optional[int] = Field(default=None, ge=0)
    delivery_fee_cents: Optional[int] = Field(default=None, ge=0)
    free_delivery_threshold_cents: Optional[int] = Field(default=None, ge=0)
    estimated_delivery_minutes: Optional[int] = Field(default=None, ge=0, le=300)
    is_active: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _strip_non_empty(value, "name", min_length=1)


# ==============================================================================
# Kitchen Read / Serviceability Schemas
# ==============================================================================


class ServiceabilityCheckResponse(BaseModel):
    """Result of checking whether a kitchen serves a given coordinate."""

    kitchen_id: uuid.UUID
    is_serviceable: bool
    is_open: bool
    status_reason: KitchenStatusReason
    next_open_at: Optional[datetime.datetime] = None
    distance_km: float
    eta_minutes: Optional[int] = None
    matched_zone: Optional[DeliveryZoneSummary] = None


class KitchenSummary(BaseModel):
    """Customer-facing summary returned by GET /api/v1/kitchens/nearby."""

    id: uuid.UUID
    name: str
    slug: str
    city: str
    currency: str
    latitude: float
    longitude: float
    is_open: bool
    status_reason: KitchenStatusReason
    next_open_at: Optional[datetime.datetime] = None
    distance_km: float
    eta_minutes: int
    matched_zone_id: uuid.UUID
    matched_zone_name: str
    delivery_fee_cents: int
    min_order_amount_cents: int
    free_delivery_threshold_cents: Optional[int] = None


class NearbyKitchensResponse(BaseModel):
    """Paginated list of nearby serviceable kitchens."""

    kitchens: List[KitchenSummary]
    total: int
    limit: int
    offset: int


class KitchenDetailResponse(BaseModel):
    """Detailed kitchen metadata, operating hours, zones, and optional serviceability."""

    id: uuid.UUID
    name: str
    slug: str
    description: Optional[str] = None
    phone: Optional[str] = None
    address_line: str
    city: str
    postal_code: Optional[str] = None
    latitude: float
    longitude: float
    timezone: str
    currency: str
    opening_hours: Dict[str, List[OpeningHoursWindow]]
    prep_time_minutes: int
    is_accepting_orders: bool
    is_active: bool
    is_open: bool
    status_reason: KitchenStatusReason
    next_open_at: Optional[datetime.datetime] = None
    delivery_zones: List[DeliveryZoneSummary]
    serviceability: Optional[ServiceabilityCheckResponse] = None


# ==============================================================================
# Kitchen Write / Ops Schemas
# ==============================================================================


class KitchenCreate(BaseModel):
    """Admin payload for onboarding a new cloud kitchen."""

    name: str = Field(..., min_length=2, max_length=120, examples=["Postik Indiranagar"])
    slug: str = Field(
        ...,
        min_length=2,
        max_length=120,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        examples=["postik-indiranagar"],
    )
    description: Optional[str] = None
    phone: Optional[str] = Field(default=None, pattern=E164_PHONE_REGEX)
    address_line: str = Field(..., min_length=3, max_length=255)
    city: str = Field(..., min_length=2, max_length=100)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    opening_hours: Dict[str, List[OpeningHoursWindow]] = Field(default_factory=dict)
    prep_time_minutes: int = Field(default=20, ge=0, le=300)
    is_accepting_orders: bool = True
    is_active: bool = True

    @field_validator("name", "address_line", "city")
    @classmethod
    def validate_text_fields(cls, value: str, info) -> str:
        min_len = 3 if info.field_name == "address_line" else 2
        return _strip_non_empty(value, info.field_name, min_length=min_len)

    @field_validator("timezone")
    @classmethod
    def validate_tz(cls, value: str) -> str:
        return _validate_timezone(value)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code (e.g. INR).")
        return cleaned

    @field_validator("opening_hours")
    @classmethod
    def validate_hours(
        cls, value: Dict[str, List[OpeningHoursWindow]]
    ) -> Dict[str, List[OpeningHoursWindow]]:
        return _validate_opening_hours(value)


class KitchenUpdate(BaseModel):
    """Admin payload for partially updating a cloud kitchen."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = None
    phone: Optional[str] = Field(default=None, pattern=E164_PHONE_REGEX)
    address_line: Optional[str] = Field(default=None, min_length=3, max_length=255)
    city: Optional[str] = Field(default=None, min_length=2, max_length=100)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    timezone: Optional[str] = Field(default=None, max_length=64)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    opening_hours: Optional[Dict[str, List[OpeningHoursWindow]]] = None
    prep_time_minutes: Optional[int] = Field(default=None, ge=0, le=300)
    is_accepting_orders: Optional[bool] = None
    is_active: Optional[bool] = None

    @field_validator("name", "address_line", "city")
    @classmethod
    def validate_text_fields(cls, value: Optional[str], info) -> Optional[str]:
        if value is None:
            return None
        min_len = 3 if info.field_name == "address_line" else 2
        return _strip_non_empty(value, info.field_name, min_length=min_len)

    @field_validator("timezone")
    @classmethod
    def validate_tz(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_timezone(value)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code (e.g. INR).")
        return cleaned

    @field_validator("opening_hours")
    @classmethod
    def validate_hours(
        cls, value: Optional[Dict[str, List[OpeningHoursWindow]]]
    ) -> Optional[Dict[str, List[OpeningHoursWindow]]]:
        if value is None:
            return None
        return _validate_opening_hours(value)


class KitchenStatusUpdate(BaseModel):
    """Kitchen Operator payload for toggling order acceptance or prep time."""

    is_accepting_orders: Optional[bool] = None
    prep_time_minutes: Optional[int] = Field(default=None, ge=0, le=300)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "KitchenStatusUpdate":
        if self.is_accepting_orders is None and self.prep_time_minutes is None:
            raise ValueError("At least one of is_accepting_orders or prep_time_minutes must be provided.")
        return self
