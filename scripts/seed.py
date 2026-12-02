"""Idempotent database seed script for local development and demos."""

from datetime import timedelta
from pathlib import Path
import sys

# Ensure project root is on sys.path when invoked as `python scripts/seed.py`.
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import select

from app.auth.security import hash_password
from app.database import SessionLocal, init_db, utc_now_naive
from app.models.booking import Booking
from app.models.enums import BookingStatus, ResourceType, UserRole
from app.models.resource import Resource
from app.models.user import User


def seed() -> None:
    init_db()
    db = SessionLocal()
    try:
        users_to_seed = [
            ("staff@campus.edu", "Lab Coordinator", "staff123", UserRole.STAFF),
            ("club@campus.edu", "Robotics Club President", "club123", UserRole.CLUB_LEADER),
            ("student@campus.edu", "Maya Student", "student123", UserRole.STUDENT),
        ]
        for email, full_name, password, role in users_to_seed:
            if db.scalar(select(User).where(User.email == email)) is None:
                db.add(
                    User(
                        email=email,
                        full_name=full_name,
                        password_hash=hash_password(password),
                        role=role,
                    )
                )
        db.commit()

        resources_to_seed = [
            ("Embedded Systems Lab", ResourceType.LAB, "Engineering Bldg B-204", 24, 2, "Oscilloscopes, FPGA boards, and soldering stations"),
            ("AI & GPU Lab", ResourceType.LAB, "CS Hall C-102", 18, 2, "Workstations equipped with dual GPUs"),
            ("Quiet Study Pod A", ResourceType.STUDY_ROOM, "Main Library Floor 2", 4, 4, "Whiteboard and power outlets"),
            ("Group Collaboration Room 3B", ResourceType.STUDY_ROOM, "Student Center 305", 10, 3, "65-inch display and conference table"),
            ("Sony A7 IV Camera Kit", ResourceType.EQUIPMENT, "Media Desk Ground Floor", 1, 1, "Includes 24-70mm lens, tripod, and 2 batteries"),
            ("DJI Mini 4 Pro Drone", ResourceType.EQUIPMENT, "Engineering Maker Cage", 1, 1, "Requires outdoor flight clearance"),
        ]
        for name, rtype, location, capacity, unit_count, description in resources_to_seed:
            if db.scalar(select(Resource).where(Resource.name == name)) is None:
                db.add(
                    Resource(
                        name=name,
                        resource_type=rtype,
                        location=location,
                        capacity=capacity,
                        unit_count=unit_count,
                        description=description,
                    )
                )
        db.commit()

        student = db.scalar(select(User).where(User.email == "student@campus.edu"))
        club = db.scalar(select(User).where(User.email == "club@campus.edu"))
        study_pod = db.scalar(select(Resource).where(Resource.name == "Quiet Study Pod A"))
        embedded_lab = db.scalar(select(Resource).where(Resource.name == "Embedded Systems Lab"))

        if student and study_pod and db.scalar(select(Booking).where(Booking.user_id == student.id)) is None:
            now = utc_now_naive().replace(minute=0, second=0, microsecond=0)
            db.add(
                Booking(
                    user_id=student.id,
                    resource_id=study_pod.id,
                    purpose="Algorithms exam prep",
                    start_time=now + timedelta(hours=2),
                    end_time=now + timedelta(hours=4),
                    status=BookingStatus.CONFIRMED,
                )
            )
        if club and embedded_lab and db.scalar(select(Booking).where(Booking.user_id == club.id)) is None:
            now = utc_now_naive().replace(minute=0, second=0, microsecond=0)
            db.add(
                Booking(
                    user_id=club.id,
                    resource_id=embedded_lab.id,
                    club_name="Campus Robotics Club",
                    purpose="Weekly rover PCB testing",
                    start_time=now + timedelta(days=1, hours=1),
                    end_time=now + timedelta(days=1, hours=4),
                    status=BookingStatus.CONFIRMED,
                )
            )
        db.commit()
        print("Database seeded successfully.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
