# Postik Delivery Backend — Epics & Story Roadmap

This roadmap tracks all backend epics following `Login` (`stories/Login/cloud_kitchen_auth_stories.md`).
Design constraints:
- **Multi-cloud-kitchen** with **area/zone-based menu tweaks** (shared base catalog + kitchen/zone overrides).
- **Two-sided app** (Customer + Kitchen Operator) backed by role-scoped endpoints (`customer`, `kitchen_staff`, `admin`).
- **No live rider GPS tracking** (order lifecycle moves cleanly through kitchen-driven status transitions).

---

## Epic Map

| Epic | Folder / Spec | Core Scope |
| :--- | :--- | :--- |
| **Epic 0: Auth & Sessions** *(Done)* | `stories/Login/cloud_kitchen_auth_stories.md` | Phone-OTP login, scoped JWTs, refresh rotation, `/auth/me` |
| **Epic 1: Kitchens, Zones & Roles** *(Ready for Discussion)* | `stories/Kitchens/kitchens_and_zones_stories.md` | `Kitchen`, `DeliveryZone`, `User.role` & `kitchen_id`, `/kitchens/nearby`, `/ops/kitchen` |
| **Epic 2: Shared Menu & Area Tweaks** | *Planned below* | Base `Category`, `MenuItem`, `AddonGroup`/`Addon` + `KitchenMenuOverride` / `ZoneMenuOverride` |
| **Epic 3: Customer Addresses** | *Planned below* | Saved `Address` records, default selection, auto-resolution to serviceable `(kitchen, zone)` |
| **Epic 4: Cart, Pricing & Payments** | *Planned below* | Server-validated `Cart` + quote calculation, `PaymentTransaction`, gateway webhooks & COD |
| **Epic 5: Orders & Kitchen Operator Queue** | *Planned below* | Idempotent `Order` creation, status state machine, customer history & `/ops/orders` live kitchen queue |

---

## High-Level Stories for Upcoming Epics

### Epic 2: Shared Menu & Area Tweaks
- **MENU-01:** Models (`Category`, `MenuItem`, `AddonGroup`, `Addon`, `KitchenMenuOverride`, `ZoneMenuOverride`) & migration.
- **MENU-02:** Menu resolution service (merge base catalog + kitchen/zone availability & price overrides for a target `(kitchen_id, zone_id)`).
- **MENU-03:** Customer menu endpoint (`GET /api/v1/kitchens/{kitchen_id}/menu?zone_id=...`) + search/filter.
- **MENU-04:** Kitchen Operator & Admin endpoints (`PATCH /api/v1/ops/menu/items/{item_id}/availability`, admin CRUD for base items & overrides).

### Epic 3: Customer Addresses
- **ADDR-01:** `Address` model (`user_id`, `label`, `address_line`, `landmark`, `postal_code`, `latitude`, `longitude`, `is_default`) & migration.
- **ADDR-02:** Address CRUD endpoints (`GET/POST /api/v1/addresses`, `PATCH/DELETE /api/v1/addresses/{id}`) + automatic serviceability preview against nearby kitchens.

### Epic 4: Cart, Pricing & Payments
- **CART-01:** `Cart` & `CartItem` models (locked to a single `kitchen_id` + `address_id`/`zone_id`) & migration.
- **CART-02:** Pricing engine (item price with overrides + add-ons + zone delivery fee + free-delivery threshold + taxes + optional promo).
- **CART-03:** Cart endpoints (`GET /api/v1/cart`, `PUT /api/v1/cart/items`, `DELETE /api/v1/cart`).
- **PAY-01:** `PaymentTransaction` model, gateway abstraction (e.g., Razorpay/Stripe + COD), `POST /api/v1/payments/intent`, and signature-verified `POST /api/v1/payments/webhook`.

### Epic 5: Orders & Kitchen Operator Queue
- **ORD-01:** `Order`, `OrderItem`, `OrderStatusEvent` models (frozen item/price snapshots, `target_delivery_at` ETA, `idempotency_key`) & migration.
- **ORD-02:** Order state machine (`PLACED` → `CONFIRMED` → `PREPARING` → `READY_FOR_PICKUP` → `OUT_FOR_DELIVERY` → `DELIVERED` / `CANCELLED`) with strict role transition rules.
- **ORD-03:** Customer endpoints (`POST /api/v1/orders`, `GET /api/v1/orders`, `GET /api/v1/orders/{id}`, `POST /api/v1/orders/{id}/cancel`).
- **ORD-04:** Kitchen Operator endpoints (`GET /api/v1/ops/orders` filtered by status & sorted by `target_delivery_at`, `POST /api/v1/ops/orders/{id}/transition`, WebSocket/SSE stream `WS /api/v1/ops/orders/stream` for instant new-order alerts).
- **ORD-05:** Push notification token registration (`POST /api/v1/devices`) and status-change alerts.
