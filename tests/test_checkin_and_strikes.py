from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database import utc_now_naive
from app.models.booking import Booking
from app.models.enums import BookingStatus, ResourceType
from app.models.resource import Resource
from app.models.user import User
from tests.conftest import auth_headers


def _create_resource(db: Session, name: str = "Camera Kit") -> Resource:
    res = Resource(
        name=name,
        resource_type=ResourceType.EQUIPMENT,
        location="Media Desk",
        capacity=1,
    )
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


def test_qr_checkin_toggle_and_checkout_state_machine(
    client: TestClient, db_session: Session, student_user: User, staff_user: User
):
    resource = _create_resource(db_session)
    now = utc_now_naive().replace(microsecond=0)

    # Booking starting in 5 minutes is inside the 15-min early check-in window
    res = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": (now + timedelta(minutes=5)).isoformat(),
            "end_time": (now + timedelta(minutes=65)).isoformat(),
            "purpose": "Film shoot",
        },
        headers=auth_headers(student_user),
    )
    assert res.status_code == 201
    booking = res.json()
    booking_id = booking["id"]
    qr_token = booking["check_in_token"]
    assert len(qr_token) == 6 and qr_token.isdigit()

    # QR check-in succeeds
    qr_res = client.post(
        "/api/bookings/check-in/qr",
        json={"check_in_token": qr_token},
        headers=auth_headers(student_user),
    )
    assert qr_res.status_code == 200
    assert qr_res.json()["status"] == "checked_in"
    assert qr_res.json()["checked_in_at"] is not None

    # Student cannot toggle checked_in back to confirmed
    student_undo = client.patch(
        f"/api/bookings/{booking_id}/check-in-toggle",
        headers=auth_headers(student_user),
    )
    assert student_undo.status_code == 403

    # Staff can toggle checked_in back to confirmed and back to checked_in
    staff_undo = client.patch(
        f"/api/bookings/{booking_id}/check-in-toggle",
        headers=auth_headers(staff_user),
    )
    assert staff_undo.status_code == 200
    assert staff_undo.json()["status"] == "confirmed"
    assert staff_undo.json()["checked_in_at"] is None

    re_checkin = client.patch(
        f"/api/bookings/{booking_id}/check-in-toggle",
        headers=auth_headers(student_user),
    )
    assert re_checkin.status_code == 200
    assert re_checkin.json()["status"] == "checked_in"

    # Student cannot check out equipment; only staff can confirm equipment return
    student_checkout = client.post(
        f"/api/bookings/{booking_id}/check-out",
        headers=auth_headers(student_user),
    )
    assert student_checkout.status_code == 403

    # Staff check-out completes the equipment booking
    checkout = client.post(
        f"/api/bookings/{booking_id}/check-out",
        headers=auth_headers(staff_user),
    )
    assert checkout.status_code == 200
    assert checkout.json()["status"] == "completed"

    # Cannot cancel or check-in after completion
    late_cancel = client.patch(
        f"/api/bookings/{booking_id}/cancel",
        headers=auth_headers(student_user),
    )
    assert late_cancel.status_code == 409


def test_checkin_window_too_early_rejected(
    client: TestClient, db_session: Session, student_user: User
):
    resource = _create_resource(db_session, "Oscilloscope")
    now = utc_now_naive().replace(microsecond=0)
    res = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": (now + timedelta(hours=2)).isoformat(),
            "end_time": (now + timedelta(hours=3)).isoformat(),
            "purpose": "Lab prep",
        },
        headers=auth_headers(student_user),
    )
    assert res.status_code == 201
    booking = res.json()
    booking_id = booking["id"]
    token = booking["check_in_token"]

    # Non-QR direct check-in is restricted to staff
    direct_denied = client.post(
        f"/api/bookings/{booking_id}/check-in",
        headers=auth_headers(student_user),
    )
    assert direct_denied.status_code == 403

    # QR check-in more than 15 minutes before start_time is rejected
    early_attempt = client.post(
        "/api/bookings/check-in/qr",
        json={"check_in_token": token},
        headers=auth_headers(student_user),
    )
    assert early_attempt.status_code == 409


def test_no_show_observer_strikes_restriction_and_staff_reset(
    client: TestClient, db_session: Session, student_user: User, staff_user: User
):
    resource = _create_resource(db_session, "Study Room 9")
    now = utc_now_naive().replace(microsecond=0)

    # Seed 3 overdue confirmed bookings (past the 15-min grace period)
    for idx in range(3):
        start = now - timedelta(hours=idx + 2)
        db_session.add(
            Booking(
                user_id=student_user.id,
                resource_id=resource.id,
                purpose=f"Missed booking {idx + 1}",
                start_time=start,
                end_time=start + timedelta(hours=1),
                status=BookingStatus.CONFIRMED,
            )
        )
    db_session.commit()

    # Staff triggers no-show sweep
    sweep = client.post(
        "/api/bookings/process-no-shows",
        headers=auth_headers(staff_user),
    )
    assert sweep.status_code == 200
    sweep_data = sweep.json()
    assert sweep_data["processed_count"] == 3
    assert student_user.id in sweep_data["restricted_user_ids"]

    # Re-running sweep is idempotent (no double strikes)
    sweep_again = client.post(
        "/api/bookings/process-no-shows",
        headers=auth_headers(staff_user),
    )
    assert sweep_again.status_code == 200
    assert sweep_again.json()["processed_count"] == 0

    # Student strike endpoint reports 3 strikes & restricted=True
    strikes = client.get("/api/users/me/strikes", headers=auth_headers(student_user))
    assert strikes.status_code == 200
    assert strikes.json()["no_show_strikes"] == 3
    assert strikes.json()["is_restricted"] is True
    assert len(strikes.json()["history"]) == 3

    # Restricted student is blocked from creating new bookings
    blocked = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": (now + timedelta(hours=3)).isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "purpose": "Blocked attempt",
        },
        headers=auth_headers(student_user),
    )
    assert blocked.status_code == 403

    # Staff resets strikes
    reset_res = client.post(
        f"/api/users/{student_user.id}/strikes/reset",
        json={"reason": "Warning acknowledged by student"},
        headers=auth_headers(staff_user),
    )
    assert reset_res.status_code == 200
    assert reset_res.json()["no_show_strikes"] == 0
    assert reset_res.json()["is_restricted"] is False

    # Student can book again after reset
    allowed = client.post(
        "/api/bookings",
        json={
            "resource_id": resource.id,
            "start_time": (now + timedelta(hours=3)).isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
            "purpose": "Allowed after reset",
        },
        headers=auth_headers(student_user),
    )
    assert allowed.status_code == 201


def test_auto_checkout_for_labs_and_study_rooms_only(
    client: TestClient, db_session: Session, student_user: User
):
    now = utc_now_naive().replace(microsecond=0)
    lab = Resource(
        name="Physics Lab",
        resource_type=ResourceType.LAB,
        location="Sci 101",
        capacity=15,
    )
    equipment = Resource(
        name="VR Headset",
        resource_type=ResourceType.EQUIPMENT,
        location="Media Desk",
        capacity=1,
    )
    db_session.add_all([lab, equipment])
    db_session.commit()
    db_session.refresh(lab)
    db_session.refresh(equipment)

    lab_booking = Booking(
        user_id=student_user.id,
        resource_id=lab.id,
        purpose="Lab experiment",
        start_time=now - timedelta(hours=2),
        end_time=now - timedelta(minutes=5),
        status=BookingStatus.CHECKED_IN,
        checked_in_at=now - timedelta(hours=2),
    )
    equip_booking = Booking(
        user_id=student_user.id,
        resource_id=equipment.id,
        purpose="VR demo",
        start_time=now - timedelta(hours=2),
        end_time=now - timedelta(minutes=5),
        status=BookingStatus.CHECKED_IN,
        checked_in_at=now - timedelta(hours=2),
    )
    db_session.add_all([lab_booking, equip_booking])
    db_session.commit()
    db_session.refresh(lab_booking)
    db_session.refresh(equip_booking)

    # Listing bookings triggers the sweep: lab auto-completes, equipment becomes 'late' + 1 strike
    res = client.get("/api/bookings", headers=auth_headers(student_user))
    assert res.status_code == 200
    statuses = {b["id"]: b["status"] for b in res.json()}
    assert statuses[lab_booking.id] == "completed"
    assert statuses[equip_booking.id] == "late"

    strikes = client.get("/api/users/me/strikes", headers=auth_headers(student_user))
    assert strikes.status_code == 200
    assert strikes.json()["no_show_strikes"] == 1


def test_equipment_unreturned_and_damaged_fee_warnings(
    client: TestClient,
    db_session: Session,
    student_user: User,
    club_user: User,
    staff_user: User,
):
    now = utc_now_naive().replace(microsecond=0)
    equip = _create_resource(db_session, "Sony Camera")
    room = Resource(
        name="Study Pod",
        resource_type=ResourceType.STUDY_ROOM,
        location="Library",
        capacity=4,
    )
    db_session.add(room)
    db_session.commit()
    db_session.refresh(room)

    overdue_equip = Booking(
        user_id=student_user.id,
        resource_id=equip.id,
        purpose="Photo assignment",
        start_time=now - timedelta(hours=3),
        end_time=now - timedelta(hours=1),
        status=BookingStatus.CHECKED_IN,
        checked_in_at=now - timedelta(hours=3),
    )
    room_booking = Booking(
        user_id=student_user.id,
        resource_id=room.id,
        purpose="Reading",
        start_time=now + timedelta(hours=2),
        end_time=now + timedelta(hours=3),
        status=BookingStatus.CONFIRMED,
    )
    db_session.add_all([overdue_equip, room_booking])
    db_session.commit()
    db_session.refresh(overdue_equip)
    db_session.refresh(room_booking)

    # Overdue unreturned equipment transitions to 'late', triggers fee warning + 1 strike
    w1 = client.get("/api/bookings/warnings/me", headers=auth_headers(student_user))
    assert w1.status_code == 200
    assert len(w1.json()) == 1
    assert w1.json()[0]["issue_type"] == "unreturned"
    assert "pay" in w1.json()[0]["message"].lower()

    strikes = client.get("/api/users/me/strikes", headers=auth_headers(student_user))
    assert strikes.status_code == 200
    assert strikes.json()["no_show_strikes"] == 1

    # Cannot flag equipment issue on a study room
    bad_flag = client.post(
        f"/api/bookings/{room_booking.id}/equipment-issue",
        json={"issue_type": "damaged"},
        headers=auth_headers(staff_user),
    )
    assert bad_flag.status_code == 400

    # Staff flags equipment as damaged -> warning updates to damaged fee notice
    flagged = client.post(
        f"/api/bookings/{overdue_equip.id}/equipment-issue",
        json={"issue_type": "damaged", "notes": "Cracked lens filter"},
        headers=auth_headers(staff_user),
    )
    assert flagged.status_code == 200
    assert flagged.json()["equipment_issue"] == "damaged"

    w2 = client.get("/api/bookings/warnings/me", headers=auth_headers(student_user))
    assert w2.status_code == 200
    assert w2.json()[0]["issue_type"] == "damaged"
    assert w2.json()[0]["notes"] == "Cracked lens filter"
    assert "pay" in w2.json()[0]["message"].lower()

    # Staff releases the flag -> cleared from booking
    cleared = client.delete(
        f"/api/bookings/{overdue_equip.id}/equipment-issue",
        headers=auth_headers(staff_user),
    )
    assert cleared.status_code == 200
    assert cleared.json()["equipment_issue"] is None

    # Another user cannot book unreturned late equipment until staff checks it out
    blocked_new = client.post(
        "/api/bookings",
        json={
            "resource_id": equip.id,
            "start_time": (now + timedelta(hours=2)).isoformat(),
            "end_time": (now + timedelta(hours=3)).isoformat(),
            "purpose": "Try to book unreturned camera",
        },
        headers=auth_headers(club_user),
    )
    assert blocked_new.status_code == 409

    # Late equipment is excluded from future availability filter until returned
    avail = client.get(
        f"/api/resources?start_time={(now + timedelta(hours=2)).isoformat()}&end_time={(now + timedelta(hours=3)).isoformat()}",
        headers=auth_headers(club_user),
    )
    assert equip.id not in [r["id"] for r in avail.json()]

    # Staff checks out late equipment -> transitions to completed and frees equipment
    staff_co = client.post(
        f"/api/bookings/{overdue_equip.id}/check-out",
        headers=auth_headers(staff_user),
    )
    assert staff_co.status_code == 200
    assert staff_co.json()["status"] == "completed"


