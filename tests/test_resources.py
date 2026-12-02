from datetime import timedelta

from fastapi.testclient import TestClient

from app.database import utc_now_naive
from app.models.user import User
from tests.conftest import auth_headers


def test_resource_crud_filtering_and_availability(
    client: TestClient, staff_user: User, student_user: User
):
    # Student cannot create a resource
    denied = client.post(
        "/api/resources",
        json={
            "name": "Unauthorized Lab",
            "resource_type": "lab",
            "location": "Room 101",
            "capacity": 10,
        },
        headers=auth_headers(student_user),
    )
    assert denied.status_code == 403

    # Staff creates lab and study room
    lab_res = client.post(
        "/api/resources",
        json={
            "name": "Robotics Lab",
            "resource_type": "lab",
            "location": "Eng 201",
            "capacity": 20,
            "description": "Kits and workstations",
        },
        headers=auth_headers(staff_user),
    )
    assert lab_res.status_code == 201
    lab_id = lab_res.json()["id"]

    room_res = client.post(
        "/api/resources",
        json={
            "name": "Study Room Alpha",
            "resource_type": "study_room",
            "location": "Library 2F",
            "capacity": 4,
        },
        headers=auth_headers(staff_user),
    )
    assert room_res.status_code == 201
    room_id = room_res.json()["id"]

    # Filter by type & min_capacity
    labs = client.get(
        "/api/resources?type=lab&min_capacity=15",
        headers=auth_headers(student_user),
    )
    assert labs.status_code == 200
    assert [r["id"] for r in labs.json()] == [lab_id]

    # Book the lab for a window
    start = (utc_now_naive() + timedelta(hours=3)).replace(microsecond=0)
    end = start + timedelta(hours=1)
    book_res = client.post(
        "/api/bookings",
        json={
            "resource_id": lab_id,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Sensor calibration",
        },
        headers=auth_headers(student_user),
    )
    assert book_res.status_code == 201

    # Availability filter should exclude the booked lab during that window
    avail_list = client.get(
        f"/api/resources?start_time={start.isoformat()}&end_time={end.isoformat()}",
        headers=auth_headers(student_user),
    )
    assert avail_list.status_code == 200
    assert [r["id"] for r in avail_list.json()] == [room_id]

    # Availability calendar endpoint returns the booked slot
    cal = client.get(
        f"/api/resources/{lab_id}/availability?date={start.date().isoformat()}",
        headers=auth_headers(student_user),
    )
    assert cal.status_code == 200
    assert len(cal.json()["booked_slots"]) == 1

    # Soft-delete hides room from default listing
    del_res = client.delete(f"/api/resources/{room_id}", headers=auth_headers(staff_user))
    assert del_res.status_code == 200
    assert del_res.json()["is_active"] is False

    active_only = client.get("/api/resources", headers=auth_headers(student_user))
    assert [r["id"] for r in active_only.json()] == [lab_id]


def test_multi_unit_availability_filter(
    client: TestClient, staff_user: User, student_user: User
):
    pod = client.post(
        "/api/resources",
        json={
            "name": "Multi Pod",
            "resource_type": "study_room",
            "location": "Lib 3F",
            "unit_count": 2,
        },
        headers=auth_headers(staff_user),
    ).json()

    start = (utc_now_naive() + timedelta(hours=3)).replace(microsecond=0)
    end = start + timedelta(hours=1)

    # Book Room 1 -> Room 2 is still free so resource remains in available list
    b1 = client.post(
        "/api/bookings",
        json={
            "resource_id": pod["id"],
            "room_number": 1,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Room 1",
        },
        headers=auth_headers(student_user),
    )
    assert b1.status_code == 201

    avail1 = client.get(
        f"/api/resources?start_time={start.isoformat()}&end_time={end.isoformat()}",
        headers=auth_headers(student_user),
    )
    assert pod["id"] in [r["id"] for r in avail1.json()]

    # Book Room 2 -> all units booked, excluded from available list
    b2 = client.post(
        "/api/bookings",
        json={
            "resource_id": pod["id"],
            "room_number": 2,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "purpose": "Room 2",
        },
        headers=auth_headers(student_user),
    )
    assert b2.status_code == 201

    avail2 = client.get(
        f"/api/resources?start_time={start.isoformat()}&end_time={end.isoformat()}",
        headers=auth_headers(student_user),
    )
    assert pod["id"] not in [r["id"] for r in avail2.json()]
