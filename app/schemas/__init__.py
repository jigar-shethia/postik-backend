"""
Pydantic Schemas Package (Data Transfer Objects)
================================================
This package exports all request validation models and response DTOs.
"""

from app.schemas.auth import (
    AuthResponse,
    RegisterRequest,
    SendOTPRequest,
    SendOTPResponse,
    TokenRefreshRequest,
    TokenRefreshResponse,
    UserResponse,
    UserRoleUpdate,
    VerifyOTPRequest,
    VerifyOTPResponse,
)
from app.schemas.health import HealthCheckResponse, ServiceStatus
from app.schemas.kitchen import (
    DeliveryZoneCreate,
    DeliveryZoneSummary,
    DeliveryZoneUpdate,
    KitchenCreate,
    KitchenDetailResponse,
    KitchenStatusUpdate,
    KitchenSummary,
    KitchenUpdate,
    NearbyKitchensResponse,
    OpeningHoursWindow,
    ServiceabilityCheckResponse,
)

__all__ = [
    "HealthCheckResponse",
    "ServiceStatus",
    "SendOTPRequest",
    "SendOTPResponse",
    "VerifyOTPRequest",
    "VerifyOTPResponse",
    "RegisterRequest",
    "TokenRefreshRequest",
    "TokenRefreshResponse",
    "UserResponse",
    "UserRoleUpdate",
    "AuthResponse",
    "OpeningHoursWindow",
    "DeliveryZoneSummary",
    "DeliveryZoneCreate",
    "DeliveryZoneUpdate",
    "ServiceabilityCheckResponse",
    "KitchenSummary",
    "NearbyKitchensResponse",
    "KitchenDetailResponse",
    "KitchenCreate",
    "KitchenUpdate",
    "KitchenStatusUpdate",
]
