# Campus Resource Reservation & Check-In System (Backend & Database + Frontend)

REST API and SQLite database for reserving university labs, study rooms, and equipment, featuring time-clash validation, QR/status check-in toggling, and automated no-show strike enforcement.

## Tech Stack
- **Python 3.13** + **FastAPI**
- **SQLAlchemy 2.x** + **SQLite** (with foreign keys + WAL mode + `BEGIN IMMEDIATE` write serialization)
- **PyJWT** + **bcrypt** authentication with Role-Based Access Control (`student`, `club_leader`, `staff`)
- **Pytest** + **HTTPX** test suite
- **HTML5 / CSS3 / Vanilla JavaScript** (`frontend/index.html`) served via Python `http.server`

## Software Design Patterns Implemented
1. **State Pattern** (`app/patterns/booking_state.py`) — `BookingState` (`ConfirmedState`, `CheckedInState`, `CompletedState`, `CancelledState`, `NoShowState`) encapsulates valid booking lifecycle transitions, check-in time windows, check-in status toggling, and no-show transition guards.
2. **Strategy Pattern** (`app/patterns/booking_policy.py`) — `BookingPolicyStrategy` (`StudentBookingPolicy`, `ClubLeaderBookingPolicy`, `StaffBookingPolicy`) encapsulates role-specific max duration, active booking limits, advance-booking horizons, and club metadata rules.
3. **Observer Pattern** (`app/patterns/booking_events.py`) — `BookingEventBus` notifies `NoShowStrikeObserver` whenever a booking transitions to `no_show`, recording an idempotent entry in `strike_logs` and restricting users at 3 strikes.

## Quickstart

```powershell
# 1. Activate virtual environment (or create it)
.\.venv\Scripts\Activate.ps1

# 2. Seed sample users, resources, and bookings
python scripts/seed.py

# 3. Start the API server
uvicorn app.main:app --reload

# 4. Start the Frontend Web Server (in a second terminal)
python -m http.server 5500 --directory frontend

#5 Open the web interface at `http://localhost:5500` (keep the FastAPI backend running on port `8000`).
```

Interactive OpenAPI/Swagger documentation is available at `http://127.0.0.1:8000/docs`.

### Demo Credentials (from `scripts/seed.py`)
| Role | Email | Password |
| :--- | :--- | :--- |
| `staff` | `staff@campus.edu` | `staff123` |
| `club_leader` | `club@campus.edu` | `club123` |
| `student` | `student@campus.edu` | `student123` |

## Running Tests

```powershell
pytest -v
```
