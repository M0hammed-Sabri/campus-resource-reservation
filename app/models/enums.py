from enum import StrEnum


class UserRole(StrEnum):
    STUDENT = "student"
    CLUB_LEADER = "club_leader"
    STAFF = "staff"


class ResourceType(StrEnum):
    LAB = "lab"
    STUDY_ROOM = "study_room"
    EQUIPMENT = "equipment"


class BookingStatus(StrEnum):
    CONFIRMED = "confirmed"
    CHECKED_IN = "checked_in"
    LATE = "late"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"
