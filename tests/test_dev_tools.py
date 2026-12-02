from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database import utc_now_naive
from app.models.enums import ResourceType
from app.models.resource import Resource
from app.models.user import User
from tests.conftest import auth_headers


def test_dev_simulation_endpoints(
    client: TestClient, db_session: Session, student_user: User
):
    room = Resource(
        name="Dev Study Room",
        resource_type=ResourceType.STUDY_ROOM,
        location="Library",
        capacity=4,
    )
    db_session.add(room)
    db_session.commit()
    db_session.refresh(room)

    now = utc_now_naive().replace(microsecond=0)
    b = client.post(
        "/api/bookings",
        json={
            "resource_id": room.id,
            "start_time": (now + timedelta(hours=2)).isoformat(),
            "end_time": (now + timedelta(hours=3)).isoformat(),
            "purpose": "Dev test",
        },
        headers=auth_headers(student_user),
    )
    assert b.status_code == 201
    booking = b.json()

    # 1. Shift into check-in window and check in via 6-digit QR code
    s1 = client.post(
        f"/api/dev/bookings/{booking['id']}/simulate-time",
        json={"target": "check_in_window"},
        headers=auth_headers(student_user),
    )
    assert s1.status_code == 200

    ci = client.post(
        "/api/bookings/check-in/qr",
        json={"check_in_token": booking["check_in_token"]},
        headers=auth_headers(student_user),
    )
    assert ci.status_code == 200
    assert ci.json()["status"] == "checked_in"

    # 2. Shift past end_time and run sweep -> study room auto-completes
    s2 = client.post(
        f"/api/dev/bookings/{booking['id']}/simulate-time",
        json={"target": "past_end_time"},
        headers=auth_headers(student_user),
    )
    assert s2.status_code == 200
    sweep = client.post("/api/dev/run-sweep", headers=auth_headers(student_user))
    assert sweep.status_code == 200

    fetched = client.get(
        f"/api/bookings/{booking['id']}", headers=auth_headers(student_user)
    )
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"

    # 3. Completed/terminal bookings cannot be simulated anymore
    blocked = client.post(
        f"/api/dev/bookings/{booking['id']}/simulate-time",
        json={"target": "check_in_window"},
        headers=auth_headers(student_user),
    )
    assert blocked.status_code == 409

    # 4. Reset my bookings clears the user's bookings
    reset_b = client.post("/api/dev/reset-my-bookings", headers=auth_headers(student_user))
    assert reset_b.status_code == 200
    assert reset_b.json()["deleted_count"] == 1
