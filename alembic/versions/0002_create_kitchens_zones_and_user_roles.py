"""0002_create_kitchens_zones_and_user_roles

Revision ID: 0002_create_kitchens_zones_and_user_roles
Revises: 0001_create_users_and_sessions
Create Date: 2026-12-14 00:46:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0002_create_kitchens_zones_and_user_roles"
down_revision: Union[str, None] = "0001_create_users_and_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --------------------------------------------------------------------------
    # 1. Create 'kitchens' table
    # --------------------------------------------------------------------------
    op.create_table(
        "kitchens",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("phone", sa.String(length=16), nullable=True),
        sa.Column("address_line", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("postal_code", sa.String(length=20), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("timezone", sa.String(length=64), server_default="Asia/Kolkata", nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("opening_hours", sa.JSON(), nullable=False),
        sa.Column("prep_time_minutes", sa.Integer(), server_default="20", nullable=False),
        sa.Column("is_accepting_orders", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("latitude >= -90.0 AND latitude <= 90.0", name="ck_kitchens_latitude_range"),
        sa.CheckConstraint("longitude >= -180.0 AND longitude <= 180.0", name="ck_kitchens_longitude_range"),
        sa.CheckConstraint("prep_time_minutes >= 0", name="ck_kitchens_prep_time_non_negative"),
    )
    op.create_index(op.f("ix_kitchens_slug"), "kitchens", ["slug"], unique=True)
    op.create_index(op.f("ix_kitchens_city"), "kitchens", ["city"], unique=False)
    op.create_index(op.f("ix_kitchens_latitude"), "kitchens", ["latitude"], unique=False)
    op.create_index(op.f("ix_kitchens_longitude"), "kitchens", ["longitude"], unique=False)

    # --------------------------------------------------------------------------
    # 2. Create 'delivery_zones' table (radius-based zones)
    # --------------------------------------------------------------------------
    op.create_table(
        "delivery_zones",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("kitchen_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("radius_km", sa.Float(), nullable=False),
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
        sa.Column("min_order_amount_cents", sa.Integer(), server_default="0", nullable=False),
        sa.Column("delivery_fee_cents", sa.Integer(), server_default="0", nullable=False),
        sa.Column("free_delivery_threshold_cents", sa.Integer(), nullable=True),
        sa.Column("estimated_delivery_minutes", sa.Integer(), server_default="15", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["kitchen_id"],
            ["kitchens.id"],
            name="fk_delivery_zones_kitchen_id_kitchens",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("radius_km > 0", name="ck_delivery_zones_radius_positive"),
        sa.CheckConstraint("min_order_amount_cents >= 0", name="ck_delivery_zones_min_order_non_negative"),
        sa.CheckConstraint("delivery_fee_cents >= 0", name="ck_delivery_zones_fee_non_negative"),
        sa.CheckConstraint(
            "free_delivery_threshold_cents IS NULL OR free_delivery_threshold_cents >= 0",
            name="ck_delivery_zones_free_threshold_non_negative",
        ),
        sa.CheckConstraint("estimated_delivery_minutes >= 0", name="ck_delivery_zones_eta_non_negative"),
    )
    op.create_index(op.f("ix_delivery_zones_kitchen_id"), "delivery_zones", ["kitchen_id"], unique=False)

    # --------------------------------------------------------------------------
    # 3. Extend 'users' with role & single-kitchen assignment
    # --------------------------------------------------------------------------
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("role", sa.String(length=20), server_default="customer", nullable=False)
        )
        batch_op.add_column(
            sa.Column("kitchen_id", sa.Uuid(as_uuid=True), nullable=True)
        )
        batch_op.create_index(op.f("ix_users_kitchen_id"), ["kitchen_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_users_kitchen_id_kitchens",
            "kitchens",
            ["kitchen_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("fk_users_kitchen_id_kitchens", type_="foreignkey")
        batch_op.drop_index(op.f("ix_users_kitchen_id"))
        batch_op.drop_column("kitchen_id")
        batch_op.drop_column("role")

    op.drop_index(op.f("ix_delivery_zones_kitchen_id"), table_name="delivery_zones")
    op.drop_table("delivery_zones")

    op.drop_index(op.f("ix_kitchens_longitude"), table_name="kitchens")
    op.drop_index(op.f("ix_kitchens_latitude"), table_name="kitchens")
    op.drop_index(op.f("ix_kitchens_city"), table_name="kitchens")
    op.drop_index(op.f("ix_kitchens_slug"), table_name="kitchens")
    op.drop_table("kitchens")
