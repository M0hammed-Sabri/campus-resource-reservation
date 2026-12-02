from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database import utc_now_naive
from app.models.enums import ResourceType
from app.models.resource import Resource
from app.models.user import User
from tests.conftest import auth_headers


def _create_resource(db: Session, name: str = "GPU Lab") -> Resource:
    res = Resource(
        name=name,
        resource_type=ResourceType.LAB,
        location="CS 101",
        capacity=12,
    )
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


def test_time_clash_validation_and_adjacent_slots(
    client: TestClient, db_session: Session, student_user: User, club_user: User
):
    resource = _create_resource(db_session)
    base = (utc_now_naive() + timedelta(hours=4)).replace(microsecond=0)
    end = base + timedelta(hours=2)

    # Initial 2h booking succeeds
    r1 = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": base.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Team project",
        },
        headers=auth_headers(student_user),
    )
    assert r1.status_code == 201
    booking_id = r1.json()["id"]

    # Partial overlap, exact overlap, and enclosing overlap all return 409
    clashes = [
        (base, end),
        (base + timedelta(minutes=30), end + timedelta(minutes=30)),
        (base - timedelta(minutes=30), base + timedelta(minutes=30)),
        (base - timedelta(hours=1), end + timedelta(hours=1)),
    ]
    for s, e in clashes:
        clash_res = client.post(
            "/api/bookings",
            json={
                "resource_id": resource.id,
                "start_time": s.isoformat(),
                "end_time": e.isoformat(),
                "purpose": "Clashing request",
            },
            headers=auth_headers(club_user),
        )
        assert clash_res.status_code == 409

    # Exact adjacent slot [end, end + 1h] is allowed
    adj = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": end.isoformat(),
            "end_time": (end + timedelta(hours=1)).isoformat(),
            "purpose": "Adjacent club session",
            "club_name": "AI Club",
        },
        headers=auth_headers(club_user),
    )
    assert adj.status_code == 201

    # Cancelling the first booking frees its time window
    cancel_res = client.patch(
        f"/api/bookings/{booking_id}/cancel",
        headers=auth_headers(student_user),
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    rebook = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": base.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Rebooked slot",
            "club_name": "AI Club",
        },
        headers=auth_headers(club_user),
    )
    assert rebook.status_code == 201
    assert rebook.json()["user_email"] == club_user.email


def test_role_policy_strategy_limits(
    client: TestClient, db_session: Session, student_user: User, club_user: User, staff_user: User
):
    r1 = _create_resource(db_session, "Room 1")
    r2 = _create_resource(db_session, "Room 2")
    r3 = _create_resource(db_session, "Room 3")
    base = (utc_now_naive() + timedelta(hours=2)).replace(microsecond=0)

    # Student cannot book non-hour increments (e.g. 4 minutes or 90 minutes)
    for mins in (4, 90):
        non_hour = client.post(
            "/api/bookings",
            json={
                "resource_id": r1.id,
                "start_time": base.isoformat(),
                "end_time": (base + timedelta(minutes=mins)).isoformat(),
                "purpose": "Short non-hour slot",
            },
            headers=auth_headers(student_user),
        )
        assert non_hour.status_code == 403

    # Student cannot exceed 2 hours
    too_long = client.post(
        "/api/bookings",
        json={
            "resource_id": r1.id,
            "start_time": base.isoformat(),
            "end_time": (base + timedelta(hours=3)).isoformat(),
            "purpose": "Long session",
        },
        headers=auth_headers(student_user),
    )
    assert too_long.status_code == 403

    # Student cannot specify club_name
    club_denied = client.post(
        "/api/bookings",
        json={
            "resource_id": r1.id,
            "start_time": base.isoformat(),
            "end_time": (base + timedelta(hours=1)).isoformat(),
            "purpose": "Club meeting",
            "club_name": "Hackers",
        },
        headers=auth_headers(student_user),
    )
    assert club_denied.status_code == 403

    # Student max active bookings = 2
    for res in (r1, r2):
        ok = client.post(
            "/api/bookings",
            json={
                "resource_id": res.id,
                "start_time": base.isoformat(),
                "end_time": (base + timedelta(hours=1)).isoformat(),
                "purpose": "Study",
            },
            headers=auth_headers(student_user),
        )
        assert ok.status_code == 201

    third = client.post(
        "/api/bookings",
        json={
            "resource_id": r3.id,
            "start_time": base.isoformat(),
            "end_time": (base + timedelta(hours=1)).isoformat(),
            "purpose": "Third booking",
        },
        headers=auth_headers(student_user),
    )
    assert third.status_code == 403

    # Club leader can book 4 hours with club_name
    club_ok = client.post(
        "/api/bookings",
        json={
            "resource_id": r3.id,
            "start_time": (base + timedelta(hours=2)).isoformat(),
            "end_time": (base + timedelta(hours=6)).isoformat(),
            "purpose": "Club hackathon prep",
            "club_name": "Robotics Club",
        },
        headers=auth_headers(club_user),
    )
    assert club_ok.status_code == 201
    assert club_ok.json()["club_name"] == "Robotics Club"

    # Staff cannot book resources
    staff_denied = client.post(
        "/api/bookings",
        json={
            "resource_id": r3.id,
            "start_time": (base + timedelta(hours=7)).isoformat(),
            "end_time": (base + timedelta(hours=8)).isoformat(),
            "purpose": "Staff attempt",
        },
        headers=auth_headers(staff_user),
    )
    assert staff_denied.status_code == 403


def test_room_number_clash_and_bounds(
    client: TestClient, db_session: Session, student_user: User, club_user: User
):
    pod = Resource(
        name="Study Pod Multi",
        resource_type=ResourceType.STUDY_ROOM,
        location="Library 2F",
        capacity=4,
        unit_count=3,
    )
    db_session.add(pod)
    db_session.commit()
    db_session.refresh(pod)

    start = (utc_now_naive() + timedelta(hours=3)).replace(microsecond=0)
    end = start + timedelta(hours=1)

    # Room 1 booking succeeds
    r1 = client.post(
        "/api/bookings",
        json={
            "resource_id": pod.id,
            "room_number": 1,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Group study",
        },
        headers=auth_headers(student_user),
    )
    assert r1.status_code == 201

    # Room 2 at the exact same time succeeds (no clash)
    r2 = client.post(
        "/api/bookings",
        json={
            "resource_id": pod.id,
            "room_number": 2,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Club prep",
        },
        headers=auth_headers(club_user),
    )
    assert r2.status_code == 201

    # Room 1 again at the same time clashes (409)
    r1_clash = client.post(
        "/api/bookings",
        json={
            "resource_id": pod.id,
            "room_number": 1,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Clash on room 1",
        },
        headers=auth_headers(club_user),
    )
    assert r1_clash.status_code == 409

    # Room 4 exceeds unit_count=3 (400)
    bad_room = client.post(
        "/api/bookings",
        json={
            "resource_id": pod.id,
            "room_number": 4,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Out of bounds room",
        },
        headers=auth_headers(club_user),
    )
    assert bad_room.status_code == 400
