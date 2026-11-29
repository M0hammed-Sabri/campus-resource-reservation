# Technical Architecture — Campus Resource Reservation & Check-In System (Backend & Database)

This document defines the backend and database technical architecture for the **Campus Resource Reservation & Check-In System**, covering its layered structure, system diagrams, technology stack rationale, SQLite data model, REST API specifications, and security/KVKK data privacy controls.

---

## 1. Overall Layered Architecture

The backend (`app/`) is organized into a **4-layer separation of concerns** to keep HTTP transport, domain rules, reusable design patterns, and database persistence decoupled:

1. **Presentation / API Layer (`app/routers/`, `app/schemas/`, `app/auth/`)**
   - Exposes REST endpoints via FastAPI routers (`auth`, `resources`, `bookings`, `users`).
   - Validates incoming JSON payloads and query parameters using Pydantic v2 schemas (`RegisterRequest`, `BookingCreate`, `ResourceCreate`, etc.) and normalizes timestamps to UTC.
   - Enforces authentication (`get_current_user`) and Role-Based Access Control (`require_roles`) before reaching business logic.

2. **Application Service Layer (`app/services/`)**
   - Coordinates multi-step workflows and database transactions:
     - `booking_service`: runs overdue no-show sweeps, enforces active booking caps, acquires SQLite write locks (`BEGIN IMMEDIATE`), performs time-clash checks, and drives check-in/check-out/cancellation.
     - `resource_service`: manages resource catalog CRUD, availability filtering, and daily slot queries.
     - `strike_service`: retrieves user strike histories and performs staff-authorized strike resets.

3. **Domain Patterns Layer (`app/patterns/`)**
   - Encapsulates core business rules behind explicit object-oriented design patterns:
     - **State Pattern** (`booking_state.py`): enforces valid booking lifecycle transitions and check-in time windows.
     - **Strategy Pattern** (`booking_policy.py`): encapsulates role-specific reservation policies (`student`, `club_leader`, `staff`).
     - **Observer Pattern** (`booking_events.py`): decouples booking `no_show` state transitions from automated strike logging and user restriction.

4. **Persistence Layer (`app/models/`, `app/database.py`)**
   - SQLAlchemy 2.x ORM models (`User`, `Resource`, `Booking`, `StrikeLog`) backed by SQLite with foreign-key enforcement (`PRAGMA foreign_keys=ON`) and Write-Ahead Logging (`PRAGMA journal_mode=WAL`).

---

## 2. Architecture Diagram

### 2.1 Layered Component & Data Flow Diagram

```mermaid
flowchart TD
    Client["Frontend Web Client (React / Next / Vue) or QR Scanner"]

    subgraph API["Presentation & Security Layer"]
        MW["CORS Middleware & FastAPI App (app/main.py)"]
        AuthDep["JWT Auth & RBAC Dependencies (app/auth/)"]
        Routers["REST Routers: auth, resources, bookings, users (app/routers/)"]
        Schemas["Pydantic v2 DTOs & UTC Normalization (app/schemas/)"]
    end

    subgraph Services["Application Service & Pattern Layer"]
        BookingSvc["Booking Service (app/services/booking_service.py)"]
        ResourceSvc["Resource Service (app/services/resource_service.py)"]
        StrikeSvc["Strike Service (app/services/strike_service.py)"]
        Strategy["Strategy: BookingPolicyStrategy"]
        State["State: BookingState"]
        Observer["Observer: BookingEventBus -> NoShowStrikeObserver"]
    end

    subgraph Persistence["Persistence Layer"]
        ORM["SQLAlchemy 2.x ORM Models (app/models/)"]
        DB[("SQLite Database: campus_reserve.db (WAL + Foreign Keys)")]
    end

    Client -->|"HTTPS / JSON + Bearer JWT"| MW
    MW --> AuthDep
    MW --> Routers
    AuthDep --> Routers
    Routers --> Schemas
    Routers --> BookingSvc
    Routers --> ResourceSvc
    Routers --> StrikeSvc
    BookingSvc --> Strategy
    BookingSvc --> State
    BookingSvc --> Observer
    BookingSvc --> ORM
    ResourceSvc --> ORM
    StrikeSvc --> ORM
    Observer --> ORM
    ORM --> DB
```

### 2.2 Booking Request & Time-Clash Execution Flow

```mermaid
sequenceDiagram
    actor User as Student / Club Leader / Staff
    participant Router as Bookings Router
    participant Service as Booking Service
    participant Policy as BookingPolicyStrategy
    participant DB as SQLite (BEGIN IMMEDIATE)

    User->>Router: POST /api/bookings (Bearer JWT)
    Router->>Service: create_booking(db, user, payload)
    Service->>Service: sweep_no_shows(db)
    Service->>Policy: validate(user, window, active_count, club_name)
    alt Policy or Strike Restriction Violated
        Policy-->>Router: HTTP 403 Forbidden
    else Policy Passed
        Service->>DB: BEGIN IMMEDIATE
        Service->>DB: SELECT clashing active bookings
        alt Time Clash Found
            Service->>DB: ROLLBACK
            Service-->>Router: HTTP 409 Conflict
        else Slot Available
            Service->>DB: INSERT Booking (status=confirmed, check_in_token)
            Service->>DB: COMMIT
            Service-->>Router: HTTP 201 Created (BookingResponse)
        end
    end
```



---

## 3. Tech Stack Justification

| Component | Chosen Technology | Justification |
| :--- | :--- | :--- |
| **Language** | **Python 3.13** | Strong readability, native `abc`/type-hint support for clean OOP design patterns, and rapid team development. |
| **Web Framework** | **FastAPI** | High-performance ASGI framework with automatic OpenAPI 3 / Swagger (`/docs`) generation, simplifying frontend-backend integration without separate API docs maintenance. |
| **Validation** | **Pydantic v2 & `pydantic-settings`** | Enforces strict request/response schemas, field constraints, and environment-based configuration with fast Rust-backed validation. |
| **ORM** | **SQLAlchemy 2.x** | Typed `Mapped` declarative models, SQLite/PostgreSQL portability (migration requires changing only `DATABASE_URL` and removing the SQLite-specific pragma/locking check), and explicit transaction control. |
| **Database** | **SQLite (WAL Mode)** | Zero-configuration, single-file database ideal for academic deployment and reproducible demos, enhanced with `PRAGMA foreign_keys=ON`, WAL concurrent reads, and `BEGIN IMMEDIATE` write serialization to prevent booking double-allocation. |
| **Auth & Crypto** | **PyJWT + `bcrypt`** | Stateless HS256 JWT tokens support decoupled frontend clients and role claims; direct `bcrypt` avoids legacy `passlib` compatibility issues on Python 3.13. |
| **Testing** | **Pytest + HTTPX (`TestClient`)** | Fast, isolated end-to-end API testing using per-test temporary SQLite databases. |

---

## 4. Database Schema & Data Model

### 4.1 Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ BOOKINGS : creates
    RESOURCES ||--o{ BOOKINGS : reserved_in
    USERS ||--o{ STRIKE_LOGS : receives
    BOOKINGS ||--o| STRIKE_LOGS : triggers

    USERS {
        int id PK
        string email UK "indexed, lowercase"
        string full_name
        string password_hash "bcrypt"
        string role "student | club_leader | staff"
        int no_show_strikes "default 0"
        datetime restricted_until "nullable UTC"
        bool is_active "default true"
        datetime created_at "UTC"
    }

    RESOURCES {
        int id PK
        string name "indexed"
        string resource_type "lab | study_room | equipment"
        string location
        int capacity "default 1"
        text description "nullable"
        bool is_active "default true"
        datetime created_at "UTC"
    }

    BOOKINGS {
        int id PK
        int user_id FK "ON DELETE CASCADE"
        int resource_id FK "ON DELETE CASCADE"
        string club_name "nullable"
        string purpose
        datetime start_time "UTC"
        datetime end_time "UTC"
        string status "confirmed | checked_in | completed | cancelled | no_show"
        string check_in_token UK "32-char UUID hex for QR"
        datetime checked_in_at "nullable UTC"
        datetime created_at "UTC"
    }

    STRIKE_LOGS {
        int id PK
        int user_id FK "ON DELETE CASCADE"
        int booking_id FK "ON DELETE SET NULL, UNIQUE"
        string reason
        int delta "+1 or negative reset"
        datetime created_at "UTC"
    }
```

### 4.2 Table Specifications & Constraints

1. **`users`**
   - Stores campus identities, hashed credentials, RBAC role (`student`, `club_leader`, `staff`), and penalty state (`no_show_strikes`, `restricted_until`).
   - `email` is normalized to lowercase on registration/login and enforced `UNIQUE`.
2. **`resources`**
   - Catalog of `lab`, `study_room`, and `equipment` items.
   - Uses soft deletion (`is_active = false`) via `DELETE /api/resources/{id}` so historical bookings and strike audit trails remain intact.
3. **`bookings`**
   - Composite index `ix_bookings_resource_window (resource_id, start_time, end_time)` accelerates time-clash detection and daily availability queries.
   - Composite index `ix_bookings_user_status (user_id, status)` accelerates active-booking-cap checks.
   - `check_in_token` holds a unique 32-character hexadecimal UUID (`uuid4().hex`) used as the QR payload.
   - **Time-Clash Predicate**: A candidate booking `[new_start, new_end)` conflicts with an active booking (`status IN ('confirmed', 'checked_in')`) on the same `resource_id` iff:
     $$\text{existing.start\_time} < \text{new\_end} \;\land\; \text{existing.end\_time} > \text{new\_start}$$
     Adjacent back-to-back bookings (`existing.end_time == new_start`) are permitted.
4. **`strike_logs`**
   - Immutable audit trail of strike increments (`delta = +1`) and staff resets (`delta = -previous_strikes`).
   - `booking_id` is `UNIQUE` (`nullable=True` for manual resets), guaranteeing at the database level that a single missed booking can never incur duplicate strikes.

---

## 5. API Specifications

- **Base URL**: `http://127.0.0.1:8000` (interactive OpenAPI docs at `/docs`, OpenAPI JSON at `/openapi.json`)
- **Authentication**: `Authorization: Bearer <access_token>` (required on all `/api/*` endpoints except `/api/auth/register` and `/api/auth/login`)
- **Datetime Format**: ISO-8601 UTC (aware offsets are normalized to UTC on ingestion)
- **Standard Error Envelope**: `{"detail": "<human-readable error message>"}`
  - `400 Bad Request` — invalid filter query pairing or range
  - `401 Unauthorized` — missing, invalid, or expired JWT / wrong credentials
  - `403 Forbidden` — role restriction, ownership mismatch, policy violation, or active strike suspension
  - `404 Not Found` — missing user, resource, booking, or QR token
  - `409 Conflict` — duplicate email, booking time clash, check-in window error, or invalid state transition
  - `422 Unprocessable Entity` — Pydantic schema validation failure

### 5.1 Health & Authentication

| Method | Path | Auth / Role | Request Body | Success Response |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | — | `200` `{"status": "ok"}` |
| `POST` | `/api/auth/register` | Public | `email`, `full_name`, `password` (min 6), `role` (`student` \| `club_leader`) | `201` `TokenResponse` (`access_token`, `token_type`, `user`) |
| `POST` | `/api/auth/login` | Public | `email`, `password` | `200` `TokenResponse` |
| `GET` | `/api/auth/me` | Any authenticated | — | `200` `UserResponse` |

### 5.2 Resource Catalog (`/api/resources`)

| Method | Path | Auth / Role | Query / Body Parameters | Success Response |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/resources` | Any authenticated | Query: `type`, `min_capacity`, `search`, `include_inactive` (`staff` only), `start_time` & `end_time` (paired) | `200` `ResourceResponse[]` |
| `GET` | `/api/resources/{resource_id}` | Any authenticated | — | `200` `ResourceResponse` |
| `GET` | `/api/resources/{resource_id}/availability` | Any authenticated | Query: `date=YYYY-MM-DD` | `200` `ResourceAvailabilityResponse` (`booked_slots[]`) |
| `POST` | `/api/resources` | `staff` | `name`, `resource_type`, `location`, `capacity`, `description` | `201` `ResourceResponse` |
| `PATCH` | `/api/resources/{resource_id}` | `staff` | Partial `ResourceUpdate` fields (`name`, `resource_type`, `location`, `capacity`, `description`, `is_active`) | `200` `ResourceResponse` |
| `DELETE` | `/api/resources/{resource_id}` | `staff` | — (soft-deactivates `is_active = false`) | `200` `ResourceResponse` |

### 5.3 Bookings, Check-In & No-Show Sweep (`/api/bookings`)

| Method | Path | Auth / Role | Query / Body Parameters | Success Response |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/bookings` | Any authenticated | `resource_id`, `start_time`, `end_time`, `purpose`, `club_name` (`club_leader`/`staff` only) | `201` `BookingResponse` (includes `check_in_token`) |
| `GET` | `/api/bookings` | Owner (`student`/`club_leader`) or All (`staff`) | Query: `resource_id`, `status` | `200` `BookingResponse[]` |
| `GET` | `/api/bookings/{booking_id}` | Owner or `staff` | — | `200` `BookingResponse` |
| `PATCH` | `/api/bookings/{booking_id}/cancel` | Owner or `staff` | — | `200` `BookingResponse` (`status: "cancelled"`) |
| `POST` | `/api/bookings/{booking_id}/check-in` | Owner or `staff` | — | `200` `BookingResponse` (`status: "checked_in"`) |
| `POST` | `/api/bookings/check-in/qr` | Owner or `staff` | `{"check_in_token": "<32-char hex>"}` | `200` `BookingResponse` (`status: "checked_in"`) |
| `PATCH` | `/api/bookings/{booking_id}/check-in-toggle` | Owner (`confirmed`→`checked_in`) / `staff` (bidirectional) | — | `200` `BookingResponse` |
| `POST` | `/api/bookings/{booking_id}/check-out` | Owner or `staff` | — | `200` `BookingResponse` (`status: "completed"`) |
| `POST` | `/api/bookings/process-no-shows` | `staff` | — | `200` `NoShowSweepResponse` (`processed_count`, `booking_ids`, `restricted_user_ids`) |

### 5.4 Users & No-Show Strikes (`/api/users`)

| Method | Path | Auth / Role | Body Parameters | Success Response |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/users/me/strikes` | Any authenticated | — | `200` `UserStrikeStatusResponse` |
| `GET` | `/api/users/{user_id}/strikes` | `staff` | — | `200` `UserStrikeStatusResponse` |
| `POST` | `/api/users/{user_id}/strikes/reset` | `staff` | `{"reason": "..."}` (optional) | `200` `UserStrikeStatusResponse` |
| `PATCH` | `/api/users/{user_id}/role` | `staff` | `{"role": "student" \| "club_leader" \| "staff"}` | `200` `UserResponse` |

#### Example Booking Request & Response
```json
// POST /api/bookings
{
  "resource_id": 1,
  "start_time": "2026-11-28T10:00:00Z",
  "end_time": "2026-11-28T12:00:00Z",
  "purpose": "Weekly rover PCB testing",
  "club_name": "Campus Robotics Club"
}

// 201 Created
{
  "id": 12,
  "user_id": 2,
  "resource_id": 1,
  "club_name": "Campus Robotics Club",
  "purpose": "Weekly rover PCB testing",
  "start_time": "2026-11-28T10:00:00",
  "end_time": "2026-11-28T12:00:00",
  "status": "confirmed",
  "check_in_token": "8d4f2b9e4f1a409cb7d1c3d2a5b6e7f8",
  "checked_in_at": null,
  "created_at": "2026-11-28T08:15:10"
}
```

---

## 6. Security & Data Privacy (Including KVKK Compliance)

### 6.1 Implemented Technical Security Controls

| Domain | Implemented Control | Code Reference |
| :--- | :--- | :--- |
| **Password Storage** | Salted `bcrypt` hashing (`bcrypt.gensalt()` + `bcrypt.hashpw()`); plaintext passwords are never stored or returned in API responses (`UserResponse` omits `password_hash`). | `app/auth/security.py`, `app/schemas/auth.py` |
| **Authentication** | Stateless HS256 JWT Bearer tokens with `sub`, `role`, `iat`, and `exp` claims (`ACCESS_TOKEN_EXPIRE_MINUTES = 1440`). Inactive accounts are rejected on every request. | `app/auth/security.py`, `app/auth/dependencies.py` |
| **Authorization (RBAC + Ownership)** | Role guards via `require_roles(UserRole.STAFF)` on admin endpoints; resource-level ownership enforcement (`_ensure_owner_or_staff`) on booking reads, check-in, cancellation, and QR scans; public registration cannot self-assign `staff`. | `app/auth/dependencies.py`, `app/routers/auth.py`, `app/services/booking_service.py` |
| **SQL Injection Prevention** | 100% parameterized SQLAlchemy 2.x ORM queries (`select(...)`, bound expressions); no string-concatenated SQL. | `app/services/*.py` |
| **Input Validation** | Strict Pydantic v2 field types, string length limits, email validation, capacity bounds (`1..500`), and time-order checks (`end_time > start_time`). | `app/schemas/*.py` |
| **Anti-Tampering & Concurrency** | Check-in reversion (`checked_in` → `confirmed`) is restricted to `staff`; QR tokens use 128-bit `uuid4().hex`; SQLite `BEGIN IMMEDIATE` prevents double-booking races. | `app/patterns/booking_state.py`, `app/services/booking_service.py` |

### 6.2 KVKK (Law No. 6698 on the Protection of Personal Data) Compliance

Under **KVKK (6698 sayılı Kişisel Verilerin Korunması Kanunu)**, the university acts as the **Data Controller (*Veri Sorumlusu*)** processing student and staff personal data (`email`, `full_name`, `role`, reservation logs, check-in timestamps, and no-show strike records).

#### Mapping Current Architecture to KVKK Principles (Article 4 & Article 12)
1. **Data Minimization (*Ölçülülük ve Sınırlılık* — Art. 4/2-c)**
   - The database collects only the minimum fields required for campus scheduling and accountability (`email`, `full_name`, `role`, `purpose`, `club_name`, timestamps, and strike counts). Sensitive personal data (*Özel Nitelikli Kişisel Veriler*, Art. 6 — e.g., national ID/TCKN, health, biometric data) is **not** collected.
2. **Access Control & Purpose Limitation (*Amaçla Bağlılık* — Art. 4/2-c & Art. 12)**
   - Students and club leaders can only view their own bookings (`GET /api/bookings`) and their own strike history (`GET /api/users/me/strikes`).
   - Availability endpoints (`GET /api/resources/{id}/availability`) expose only `booking_id`, `start_time`, `end_time`, and `status`—**no** user names, emails, or booking purposes are leaked to other users browsing room calendars.
3. **Data Integrity & Accuracy (*Doğruluk ve Güncellik* — Art. 4/2-b)**
   - Foreign-key constraints, unique `booking_id` in `strike_logs`, and staff reset endpoints (`POST /api/users/{id}/strikes/reset`) ensure disciplinary strike records remain accurate, auditable, and correctable.

#### Required Production Hardening Checklist for Full KVKK Deployment
Before deploying beyond local academic evaluation, the following operational and technical controls should be enabled:
- **Disclosure & Consent (*Aydınlatma Yükümlülüğü* — Art. 10)**: Present a campus privacy notice (*Aydınlatma Metni*) during registration and record a consent/acknowledgment timestamp.
- **Data Subject Rights (*İlgili Kişi Hakları* — Art. 11)**: Add self-service or staff-triggered **data export** (JSON) and **account erasure/anonymization** endpoints (anonymizing `email` and `full_name` on closed accounts while preserving anonymized capacity statistics).
- **Retention & Destruction (*Saklama ve İmha* — Art. 7)**: Configure a scheduled retention job to purge or anonymize historical `bookings` and `strike_logs` after the university's defined academic retention period (e.g., graduation + 1 semester).
- **Transport & Secret Management (Art. 12)**: Enforce HTTPS/TLS 1.2+ at the reverse proxy, inject a cryptographically random `JWT_SECRET_KEY` via environment variables (`.env` / secrets manager), restrict `CORS_ORIGINS` to the frontend origin instead of `["*"]`, and encrypt backups at rest.
