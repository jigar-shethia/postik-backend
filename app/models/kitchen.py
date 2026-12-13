"""
Cloud Kitchen & Delivery Zone Database Models
=============================================
Defines the `kitchens` and `delivery_zones` tables for Postik's multi-cloud-kitchen
delivery platform.

Each `Kitchen` represents a physical cloud kitchen branch with its coordinates,
timezone, currency (defaulting to INR), opening hours, prep time, and live
order-acceptance toggle. Each `DeliveryZone` defines a radius-based delivery
tier around a kitchen (e.g. Inner 3 km vs. Outer 6 km) with priority, fee,
minimum order amount, and transit ETA.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.user import User


class Kitchen(Base, TimestampMixin):
    """SQLAlchemy ORM model representing a physical cloud kitchen location."""

    __tablename__ = "kitchens"
    __table_args__ = (
        CheckConstraint("latitude >= -90.0 AND latitude <= 90.0", name="ck_kitchens_latitude_range"),
        CheckConstraint("longitude >= -180.0 AND longitude <= 180.0", name="ck_kitchens_longitude_range"),
        CheckConstraint("prep_time_minutes >= 0", name="ck_kitchens_prep_time_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    address_line: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    postal_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    latitude: Mapped[float] = mapped_column(Float, index=True, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, index=True, nullable=False)

    timezone: Mapped[str] = mapped_column(
        String(64),
        default="Asia/Kolkata",
        server_default="Asia/Kolkata",
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        default="INR",
        server_default="INR",
        nullable=False,
    )
    opening_hours: Mapped[Dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )
    prep_time_minutes: Mapped[int] = mapped_column(
        Integer,
        default=20,
        server_default="20",
        nullable=False,
    )
    is_accepting_orders: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False,
    )

    delivery_zones: Mapped[List["DeliveryZone"]] = relationship(
        "DeliveryZone",
        back_populates="kitchen",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    staff_members: Mapped[List["User"]] = relationship(
        "User",
        back_populates="kitchen",
        lazy="selectin",
    )


class DeliveryZone(Base, TimestampMixin):
    """
    SQLAlchemy ORM model representing a radius-based delivery tier for a Kitchen.

    Monetary amounts are stored as integer minor units (e.g., paise for INR).
    """

    __tablename__ = "delivery_zones"
    __table_args__ = (
        CheckConstraint("radius_km > 0", name="ck_delivery_zones_radius_positive"),
        CheckConstraint("min_order_amount_cents >= 0", name="ck_delivery_zones_min_order_non_negative"),
        CheckConstraint("delivery_fee_cents >= 0", name="ck_delivery_zones_fee_non_negative"),
        CheckConstraint(
            "free_delivery_threshold_cents IS NULL OR free_delivery_threshold_cents >= 0",
            name="ck_delivery_zones_free_threshold_non_negative",
        ),
        CheckConstraint("estimated_delivery_minutes >= 0", name="ck_delivery_zones_eta_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    kitchen_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("kitchens.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    radius_km: Mapped[float] = mapped_column(Float, nullable=False)
    priority: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    min_order_amount_cents: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    delivery_fee_cents: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    free_delivery_threshold_cents: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    estimated_delivery_minutes: Mapped[int] = mapped_column(
        Integer,
        default=15,
        server_default="15",
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False,
    )

    kitchen: Mapped["Kitchen"] = relationship(
        "Kitchen",
        back_populates="delivery_zones",
    )
