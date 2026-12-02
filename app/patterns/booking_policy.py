from abc import ABC, abstractmethod
from datetime import datetime, timedelta

from app.models.enums import UserRole
from app.models.user import User


class PolicyViolationError(Exception):
    """Raised when a booking request violates the caller's role policy."""


class BookingPolicyStrategy(ABC):
    """Strategy Pattern interface for role-based reservation rules."""

    max_duration_hours: int
    max_active_bookings: int | None
    advance_days: int
    allow_club_name: bool

    def validate(
        self,
        *,
        user: User,
        start_time: datetime,
        end_time: datetime,
        active_booking_count: int,
        club_name: str | None,
        now: datetime,
    ) -> None:
        if user.restricted_until is not None and user.restricted_until > now:
            raise PolicyViolationError(
                f"Booking privileges are restricted until {user.restricted_until.isoformat()}Z "
                "due to no-show strikes."
            )

        if start_time < now - timedelta(minutes=1):
            raise PolicyViolationError("Cannot create a booking in the past.")

        duration = end_time - start_time
        total_seconds = int(duration.total_seconds())
        if duration < timedelta(hours=1) or total_seconds % 3600 != 0:
            raise PolicyViolationError(
                "Bookings must be in exact 1-hour session increments (e.g., 1 hour, 2 hours)."
            )

        if duration > timedelta(hours=self.max_duration_hours):
            raise PolicyViolationError(
                f"Maximum booking duration for role '{user.role.value}' is "
                f"{self.max_duration_hours} hours ({self.max_duration_hours} session(s))."
            )

        if start_time > now + timedelta(days=self.advance_days):
            raise PolicyViolationError(
                f"Role '{user.role.value}' may book at most {self.advance_days} days in advance."
            )

        if (
            self.max_active_bookings is not None
            and active_booking_count >= self.max_active_bookings
        ):
            raise PolicyViolationError(
                f"Active booking limit ({self.max_active_bookings}) reached for role "
                f"'{user.role.value}'."
            )

        self._validate_club_field(user=user, club_name=club_name)

    @abstractmethod
    def _validate_club_field(self, *, user: User, club_name: str | None) -> None:
        """Validate whether club_name is allowed or required for this role."""


class StudentBookingPolicy(BookingPolicyStrategy):
    max_duration_hours = 2
    max_active_bookings = 2
    advance_days = 7
    allow_club_name = False

    def _validate_club_field(self, *, user: User, club_name: str | None) -> None:
        if club_name and club_name.strip():
            raise PolicyViolationError(
                "Only club leaders or staff may attach a student club name to a booking."
            )


class ClubLeaderBookingPolicy(BookingPolicyStrategy):
    max_duration_hours = 4
    max_active_bookings = 5
    advance_days = 30
    allow_club_name = True

    def _validate_club_field(self, *, user: User, club_name: str | None) -> None:
        # Club leaders may optionally specify a club_name for club events.
        return


class StaffBookingPolicy(BookingPolicyStrategy):
    max_duration_hours = 12
    max_active_bookings = None
    advance_days = 90
    allow_club_name = True

    def _validate_club_field(self, *, user: User, club_name: str | None) -> None:
        return


POLICY_REGISTRY: dict[UserRole, BookingPolicyStrategy] = {
    UserRole.STUDENT: StudentBookingPolicy(),
    UserRole.CLUB_LEADER: ClubLeaderBookingPolicy(),
    UserRole.STAFF: StaffBookingPolicy(),
}


def get_policy_for_role(role: UserRole) -> BookingPolicyStrategy:
    """Return the booking policy strategy associated with the given UserRole."""
    return POLICY_REGISTRY[role]
