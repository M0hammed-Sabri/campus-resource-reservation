from fastapi.testclient import TestClient

from app.models.user import User
from tests.conftest import auth_headers


def test_register_login_and_me(client: TestClient):
    res = client.post(
        "/api/auth/register",
        json={
            "email": "Alice@Campus.edu",
            "full_name": "Alice Smith",
            "password": "secret123",
            "role": "student",
        },
    )
    assert res.status_code == 201
    data = res.json()
    assert data["user"]["email"] == "alice@campus.edu"
    assert data["user"]["role"] == "student"
    token = data["access_token"]

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/register",
        json={
            "email": "alice@campus.edu",
            "full_name": "Alice Dup",
            "password": "secret123",
            "role": "student",
        },
    )
    assert dup.status_code == 409

    # Login succeeds
    login_res = client.post(
        "/api/auth/login",
        json={"email": "alice@campus.edu", "password": "secret123"},
    )
    assert login_res.status_code == 200
    assert "access_token" in login_res.json()

    # /me returns profile
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["full_name"] == "Alice Smith"


def test_invalid_login_and_role_guards(client: TestClient, student_user: User, staff_user: User):
    bad_login = client.post(
        "/api/auth/login",
        json={"email": student_user.email, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    # Student cannot promote roles
    forbidden = client.patch(
        f"/api/users/{student_user.id}/role",
        json={"role": "club_leader"},
        headers=auth_headers(student_user),
    )
    assert forbidden.status_code == 403

    # Staff can promote roles
    promoted = client.patch(
        f"/api/users/{student_user.id}/role",
        json={"role": "club_leader"},
        headers=auth_headers(staff_user),
    )
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "club_leader"

    # Staff can reset strikes by email
    reset_email = client.post(
        "/api/users/strikes/reset-by-email",
        json={"email": student_user.email, "reason": "Email reset test"},
        headers=auth_headers(staff_user),
    )
    assert reset_email.status_code == 200
    assert reset_email.json()["no_show_strikes"] == 0
