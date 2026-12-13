# Cloud Kitchens, Zones & Role Access — Implementation Stories (v1)

This specification defines **Epic 1 (Kitchens, Delivery Zones & Role Foundation)** for Postik's multi-cloud-kitchen delivery backend (FastAPI + Async SQLAlchemy 2.0 + Redis).

It establishes the spatial anchor (`Kitchen`, `DeliveryZone`) and role-scoped access (`customer`, `kitchen_staff`, `admin`) required by all downstream epics (Menu Tweaks, Addresses, Cart/Payments, and Customer + Kitchen Operator Order Flows).

---

## Architecture & Request Flow Overview

```
[Client App sends lat, lng]
       │
       ▼
[GET /api/v1/kitchens/nearby?lat=...&lng=...]
       │
       ├── 1. Load active kitchens + zones (Redis cache -> fallback DB query)
       ├── 2. Spatial filter: Bounding-box pre-check -> exact Haversine radius match
       ├── 3. Resolve best matching DeliveryZone per kitchen (by priority / tightest match)
       ├── 4. Evaluate real-time open status (is_accepting_orders + timezone + opening_hours)
       └── 5. Compute ETA (prep_time_minutes + zone.estimated_delivery_minutes) & sort results

[Kitchen Operator / Admin]
       │
       ▼
[PATCH /api/v1/ops/kitchen/status] (or /api/v1/admin/kitchens/...)
       └── Role guard verifies user.role == "kitchen_staff" (scoped to user.kitchen_id) or "admin"
```

---

## Story Index

- **STORY-01:** Database Models (`Kitchen`, `DeliveryZone`, `User` role & `kitchen_id`) & Alembic Migration
- **STORY-02:** Geospatial (Haversine Radius), Zone Resolution & Operating-Hours Service
- **STORY-03:** Pydantic Validation Schemas & Response DTOs
- **STORY-04:** Authenticated Discovery & Serviceability Endpoints (`GET /kitchens/nearby`, `/{id}`, `/{id}/serviceability`)
- **STORY-05:** Redis Read-Through Caching & Invalidation
- **STORY-06:** Role-Scoped Auth Guards, Kitchen Operator & Admin Endpoints
- **STORY-07:** Dev Seed Data & Automated Test Suite

---

### STORY-01: Database Models (`Kitchen`, `DeliveryZone`, `User` Role Extension) & Alembic Migration

- **Goal:** Define persistent schemas for multiple cloud kitchen locations, configurable delivery zones, and staff-to-kitchen role assignment.
- **Dependencies:** Existing `User` model (`app/models/user.py`) and Alembic setup.
- **Tasks:**
  1. Create `app/models/kitchen.py` with `Kitchen(Base, TimestampMixin)` (`kitchens` table):
     - `id`: UUID (Primary Key, default `uuid.uuid4`)
     - `name`: String(120), non-nullable
     - `slug`: String(120), unique, indexed, non-nullable
     - `description`: Text, nullable
     - `phone`: String(16), nullable
     - `address_line`: String(255), non-nullable
     - `city`: String(100), indexed, non-nullable
     - `postal_code`: String(20), nullable
     - `latitude`: Float, indexed, non-nullable
     - `longitude`: Float, indexed, non-nullable
     - `timezone`: String(64), default `"Asia/Kolkata"`, non-nullable (IANA timezone)
     - `currency`: String(3), default `"INR"`, non-nullable
     - `opening_hours`: JSON, non-nullable (per-weekday open/close windows, e.g., `{"mon": [{"open": "10:00", "close": "23:00"}]}`)
     - `prep_time_minutes`: Integer, default `20`, non-nullable
     - `is_accepting_orders`: Boolean, default `True`, non-nullable (instant kitchen-level pause toggle)
     - `is_active`: Boolean, default `True`, non-nullable (soft-enable/disable)
  2. Define `DeliveryZone(Base, TimestampMixin)` (`delivery_zones` table) in `app/models/kitchen.py` (strictly radius-based for v1):
     - `id`: UUID (Primary Key, default `uuid.uuid4`)
     - `kitchen_id`: UUID, ForeignKey(`kitchens.id`, ondelete=`CASCADE`), indexed, non-nullable
     - `name`: String(100), non-nullable (e.g., `"Inner 3km"`, `"Outer 6km"`)
     - `radius_km`: Float, non-nullable (`> 0`)
     - `priority`: Integer, default `0`, non-nullable (tie-breaker when multiple zones overlap for a kitchen)
     - `min_order_amount_cents`: Integer, default `0`, non-nullable
     - `delivery_fee_cents`: Integer, default `0`, non-nullable
     - `free_delivery_threshold_cents`: Integer, nullable
     - `estimated_delivery_minutes`: Integer, default `15`, non-nullable
     - `is_active`: Boolean, default `True`, non-nullable
  3. Extend `User` in `app/models/user.py`:
     - `role`: String(20), default `"customer"`, non-nullable (`"customer"` | `"kitchen_staff"` | `"admin"`)
     - `kitchen_id`: UUID, ForeignKey(`kitchens.id`, ondelete=`SET NULL`), indexed, nullable (assigned cloud kitchen for `kitchen_staff`)
  4. Export `Kitchen` and `DeliveryZone` in `app/models/__init__.py`.
  5. Generate Alembic migration `0002_create_kitchens_zones_and_user_roles.py` compatible with both PostgreSQL and local SQLite dev DBs.
- **Acceptance Criteria:**
  - `alembic upgrade head` creates `kitchens` and `delivery_zones` and adds `role` + `kitchen_id` to `users` cleanly.
  - Existing user rows default to `role="customer"` and `kitchen_id=None`.
  - Deleting a `Kitchen` cascades deletion to its `DeliveryZone` rows and sets `users.kitchen_id` to `NULL`.

---

### STORY-02: Geospatial, Zone Resolution & Operating-Hours Service

- **Goal:** Implement pure, testable domain logic for distance calculation, zone matching, and timezone-aware open/closed status.
- **Dependencies:** STORY-01.
- **Tasks:**
  1. Create `app/services/kitchen_service.py`:
     - `haversine_distance_km(lat1, lng1, lat2, lng2) -> float`: Great-circle distance in km.
     - `match_delivery_zone(distance_km, zones) -> Optional[DeliveryZone]`:
       - Filter to `zone.is_active == True` and `distance_km <= zone.radius_km`.
       - If multiple zones match for the same kitchen, select highest `priority` (breaking ties by lowest `delivery_fee_cents`, then smallest `radius_km`).
     - `evaluate_kitchen_status(kitchen, now_utc=None) -> KitchenStatusResult`:
       - Check `is_active` and `is_accepting_orders`.
       - Convert `now_utc` to `ZoneInfo(kitchen.timezone)` and check `opening_hours` (supporting multiple intervals per day and overnight shifts past midnight).
       - Return `(is_open, status_reason, next_open_at)`.
     - `calculate_eta_minutes(kitchen, zone) -> int`: `kitchen.prep_time_minutes + zone.estimated_delivery_minutes`.
- **Acceptance Criteria:**
  - Overnight windows (e.g., `18:00` to `02:00`) evaluate accurately across midnight in the kitchen's local timezone.
  - Overlapping concentric zones consistently pick the highest-priority matching tier.

---

### STORY-03: Pydantic Validation Schemas & Response DTOs

- **Goal:** Define strict request validation and clean API serialization schemas for kitchens, zones, serviceability checks, and user role fields.
- **Dependencies:** STORY-01.
- **Tasks:**
  1. Update `UserResponse` in `app/schemas/auth.py` to include `role: str` and `kitchen_id: Optional[UUID] = None`.
  2. Create `app/schemas/kitchen.py`:
     - Coordinate validators: `latitude` (`-90.0 <= lat <= 90.0`), `longitude` (`-180.0 <= lng <= 180.0`).
     - `OpeningHoursWindow`: `open` & `close` in `HH:MM` 24-hour format.
     - `DeliveryZoneSummary` / `DeliveryZoneCreate` / `DeliveryZoneUpdate` (validate `radius_km > 0`).
     - `KitchenSummary`: `id`, `name`, `slug`, `city`, `currency`, `latitude`, `longitude`, `is_open`, `status_reason`, `distance_km`, `eta_minutes`, `matched_zone_id`, `matched_zone_name`, `delivery_fee_cents`, `min_order_amount_cents`, `free_delivery_threshold_cents`.
     - `KitchenDetailResponse`: full kitchen metadata, `opening_hours`, `timezone`, `prep_time_minutes`, `is_open`, `is_accepting_orders`, active `delivery_zones`, and optional serviceability block if `lat`/`lng` supplied.
     - `ServiceabilityCheckResponse`: `is_serviceable`, `is_open`, `reason`, `distance_km`, `eta_minutes`, `matched_zone`.
     - `KitchenCreate` / `KitchenUpdate` / `KitchenStatusUpdate`.
- **Acceptance Criteria:**
  - Out-of-bounds coordinates (e.g., `lat=120`) fail with HTTP 422.
  - Creating a zone with `radius_km <= 0` fails with HTTP 422.
  - `/api/v1/auth/me` and `/api/v1/auth/register` return `role` and `kitchen_id` so clients can route by role immediately.

---

### STORY-04: Authenticated Discovery & Serviceability Endpoints

- **Goal:** Expose authenticated endpoints (requiring Bearer access JWT via `get_current_user`) to discover nearby serviceable kitchens and verify coverage for a coordinate.
- **Dependencies:** STORY-01, STORY-02, STORY-03.
- **Tasks:**
  1. Create `app/api/v1/endpoints/kitchens.py` protected by `get_current_user` and register under `/kitchens` in `app/api/v1/router.py`:
     - `GET /api/v1/kitchens/nearby`:
       - Query params: `lat: float`, `lng: float`, `include_closed: bool = False`, `limit: int = 20`, `offset: int = 0`.
       - Return serviceable kitchens matching at least one active zone, sorted by `is_open` desc, then `distance_km` asc.
     - `GET /api/v1/kitchens/{kitchen_id}`:
       - Optional query params `lat`, `lng`.
       - Return HTTP 404 if kitchen does not exist or `is_active == False`.
     - `GET /api/v1/kitchens/{kitchen_id}/serviceability`:
       - Required query params: `lat`, `lng`.
       - Used by Address & Cart flows to confirm the selected kitchen still serves the chosen address.
- **Acceptance Criteria:**
  - Unauthenticated requests are rejected (HTTP 401/403).
  - Coordinates outside all delivery zones are excluded from `/nearby` and return `is_serviceable: false` on `/serviceability`.
  - Paused or closed kitchens are excluded by default unless `include_closed=true`.

---

### STORY-05: Redis Read-Through Caching & Invalidation

- **Goal:** Keep `/nearby` and `/serviceability` fast under browse traffic without serving stale kitchen pause/zone changes.
- **Dependencies:** STORY-01, STORY-04.
- **Tasks:**
  1. Cache active kitchens + zones snapshot in Redis (`kitchens:active:v1`, TTL 300s).
  2. Build helper `invalidate_kitchen_cache(redis)` called whenever a kitchen or delivery zone is created, updated, paused/resumed, or deleted.
  3. Re-evaluate time-dependent `is_open` dynamically in Python against the cached `opening_hours` so open/closed transitions happen without cache staleness.
- **Acceptance Criteria:**
  - Repeated `/nearby` calls hit Redis instead of querying PostgreSQL.
  - Toggling `is_accepting_orders` immediately reflects on the next `/nearby` call.

---

### STORY-06: Role-Scoped Auth Guards, Kitchen Operator & Admin Endpoints

- **Goal:** Enforce `kitchen_staff` and `admin` permissions and expose kitchen management + live operator pause/status endpoints.
- **Dependencies:** STORY-01, STORY-03, STORY-05.
- **Tasks:**
  1. Add role dependencies in `app/api/deps.py`:
     - `get_current_admin`: requires `user.role == "admin"`.
     - `get_current_kitchen_staff`: requires `user.role in ("kitchen_staff", "admin")` and valid `user.kitchen_id` (when `kitchen_staff`).
  2. Create `app/api/v1/endpoints/ops_kitchens.py` mounted under `/ops`:
     - `GET /api/v1/ops/kitchen` — returns the staff member's assigned kitchen + zones.
     - `PATCH /api/v1/ops/kitchen/status` — staff toggles `is_accepting_orders` / `prep_time_minutes` for their assigned kitchen only.
  3. Create `app/api/v1/endpoints/admin_kitchens.py` mounted under `/admin`:
     - `POST /api/v1/admin/kitchens` — create kitchen.
     - `PATCH /api/v1/admin/kitchens/{kitchen_id}` — update metadata/hours/prep time.
     - `POST /api/v1/admin/kitchens/{kitchen_id}/zones` — add delivery zone.
     - `PATCH /api/v1/admin/zones/{zone_id}` — update fees/radius/active flag.
     - `DELETE /api/v1/admin/zones/{zone_id}` — deactivate/remove zone.
- **Acceptance Criteria:**
  - Customer accounts calling `/ops/*` or `/admin/*` receive HTTP 403 Forbidden.
  - `kitchen_staff` cannot modify a kitchen other than their assigned `kitchen_id`.
  - Creating a kitchen with a duplicate `slug` returns HTTP 409 Conflict.

---

### STORY-07: Dev Seed Data & Automated Test Suite

- **Goal:** Provide realistic local dev seed data (kitchens, zones, and sample staff user) and full unit + integration test coverage.
- **Dependencies:** STORIES 01 through 06.
- **Tasks:**
  1. Create seed helper `app/db/seed_kitchens.py` with 2–3 sample cloud kitchens, tiered delivery zones, and a dev `kitchen_staff` account.
  2. Create `tests/test_kitchens.py`:
     - Unit tests: Haversine accuracy, point-in-polygon, overnight opening hours, timezone shifts, overlapping zone priority.
     - Integration tests: `/nearby` sorting & filtering, `/serviceability` in/out of range, `/ops/kitchen/status` pause toggle + Redis cache invalidation, role authorization (`customer` vs `kitchen_staff` vs `admin`).
- **Acceptance Criteria:**
  - `pytest tests/` passes 100%.
