"""
User Database Model
===================
This module defines the 'users' table in PostgreSQL for customer profiles.

Beginner Concepts:
------------------
1. **Phone-First Identity**:
   In this system, a user's mobile phone number in E.164 format (e.g., "+1234567890")
   is the primary unique identifier for login. Email is optional.

2. **Database Indexes (`index=True`)**:
   An index is like an alphabetical index at the back of a textbook. Instead of scanning 
   every single row in a table of 1,000,000 users (O(N) full table scan), an index allows 
   PostgreSQL to locate a user by phone or email in microseconds (O(log N)).

3. **Unique Constraints (`unique=True`)**:
   Ensures at the database engine level that no two user rows can ever have the same phone 
   number or email address.

4. **ORM Relationships (`relationship(...)`)**:
   SQLAlchemy allows you to navigate between related tables in Python objects.
   For example, `user.sessions` will return a list of all active/past refresh sessions 
   belonging to that user.
"""

from enum import Enum
import uuid
from typing import TYPE_CHECKING, List, Optional
from sqlalchemy import Boolean, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.kitchen import Kitchen
    from app.models.session import RefreshSession


class UserRole(str, Enum):
    """Supported authorization roles for Postik users."""

    CUSTOMER = "customer"
    KITCHEN_STAFF = "kitchen_staff"
    ADMIN = "admin"


class User(Base, TimestampMixin):
    """
    SQLAlchemy Model representing the 'users' table in PostgreSQL.
    
    Columns:
    --------
    id         : UUID Primary Key.
    phone      : Customer mobile number in E.164 format (e.g. +1234567890). Unique & indexed.
    name       : Customer full name (used for orders and delivery labels).
    email      : Customer email address. Optional, unique & indexed.
    role       : User role ('customer', 'kitchen_staff', or 'admin').
    kitchen_id : Assigned cloud kitchen UUID for 'kitchen_staff' users (1 staff -> 1 kitchen).
    is_active  : Boolean flag allowing administrators to suspend or deactivate accounts.
    created_at : Automatically populated timestamp (from TimestampMixin).
    updated_at : Automatically refreshed timestamp (from TimestampMixin).
    """
    __tablename__ = "users"

    # UUID Primary Key
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    # Phone Number (E.164 standard, max 16 chars including '+')
    phone: Mapped[str] = mapped_column(
        String(16),
        unique=True,
        index=True,
        nullable=False,
    )

    # Customer Name (up to 100 characters)
    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # Optional Email Address
    email: Mapped[Optional[str]] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=True,
    )

    # Role & Optional Cloud Kitchen Assignment (1 kitchen_staff -> 1 kitchen)
    role: Mapped[str] = mapped_column(
        String(20),
        default=UserRole.CUSTOMER.value,
        server_default=UserRole.CUSTOMER.value,
        nullable=False,
    )
    kitchen_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("kitchens.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )

    # Account Status
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    # Relationship to assigned cloud kitchen (for kitchen_staff)
    kitchen: Mapped[Optional["Kitchen"]] = relationship(
        "Kitchen",
        back_populates="staff_members",
    )

    # Relationship to user's refresh sessions (cascades deletion)
    sessions: Mapped[List["RefreshSession"]] = relationship(
        "RefreshSession",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
