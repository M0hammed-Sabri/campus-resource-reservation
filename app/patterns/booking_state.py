from abc import ABC, abstractmethod
from datetime import datetime, timedelta

from app.config import settings
from app.models.booking import Booking
from app.models.enums import BookingStatus


class InvalidStateTransitionError(Exception):
    """Raised when an operation is invalid for the booking's current state."""


class CheckInWindowError(Exception):
    """Raised when check-in is attempted outside the allowed time window."""


class StatePermissionError(Exception):
    """Raised when the caller lacks permission for a state transition."""


class BookingState(ABC):
    """State Pattern interface encapsulating booking lifecycle transitions."""

    status: BookingStatus

    def check_in(
        self, booking: Booking, now: datetime, *, is_staff: bool = False
    ) -> BookingStatus:
        raise InvalidStateTransitionError(
            f"Cannot check in when booking is '{self.status.value}'."
        )

    def toggle_check_in(
        self, booking: Booking, now: datetime, *, is_staff: bool = False
    ) -> BookingStatus:
        raise InvalidStateTransitionError(
            f"Cannot toggle check-in when booking is '{self.status.value}'."
        )

    def check_out(self, booking: Booking, now: datetime) -> BookingStatus:
        raise InvalidStateTransitionError(
            f"Cannot check out when booking is '{self.status.value}'."
        )

    def mark_late(self, booking: Booking, now: datetime) -> BookingStatus:
        raise InvalidStateTransitionError(
            f"Cannot mark booking as late when status is '{self.status.value}'."
        )

    def cancel(self, booking: Booking) -> BookingStatus:
        raise InvalidStateTransitionError(
            f"Cannot cancel a booking in '{self.status.value}' status."
        )

    @abstractmethod
    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        """Transition an un-checked-in booking to no_show if past grace period."""


class ConfirmedState(BookingState):
    status = BookingStatus.CONFIRMED

    def _validate_check_in_window(
        self, booking: Booking, now: datetime, *, is_staff: bool
    ) -> None:
        if is_staff:
            if now > booking.end_time:
                raise CheckInWindowError("Cannot check in after the booking has ended.")
            return

        earliest = booking.start_time - timedelta(minutes=settings.check_in_early_minutes)
        latest = booking.start_time + timedelta(minutes=settings.no_show_grace_minutes)
        if now < earliest:
            raise CheckInWindowError(
                f"Check-in opens {settings.check_in_early_minutes} minutes before start_time."
            )
        if now > latest:
            raise CheckInWindowError(
                "Check-in grace period has expired; booking is eligible for no-show."
            )

    def check_in(
        self, booking: Booking, now: datetime, *, is_staff: bool = False
    ) -> BookingStatus:
        self._validate_check_in_window(booking, now, is_staff=is_staff)
        booking.status = BookingStatus.CHECKED_IN
        booking.checked_in_at = now
        return BookingStatus.CHECKED_IN

    def toggle_check_in(
        self, booking: Booking, now: datetime, *, is_staff: bool = False
    ) -> BookingStatus:
        return self.check_in(booking, now, is_staff=is_staff)

    def cancel(self, booking: Booking) -> BookingStatus:
        booking.status = BookingStatus.CANCELLED
        return BookingStatus.CANCELLED

    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        deadline = booking.start_time + timedelta(minutes=grace_minutes)
        if now <= deadline:
            raise InvalidStateTransitionError(
                "Booking is still within the check-in grace period."
            )
        booking.status = BookingStatus.NO_SHOW
        return BookingStatus.NO_SHOW


class CheckedInState(BookingState):
    status = BookingStatus.CHECKED_IN

    def toggle_check_in(
        self, booking: Booking, now: datetime, *, is_staff: bool = False
    ) -> BookingStatus:
        if not is_staff:
            raise StatePermissionError(
                "Only staff can revert a checked-in booking back to confirmed."
            )
        booking.status = BookingStatus.CONFIRMED
        booking.checked_in_at = None
        return BookingStatus.CONFIRMED

    def check_out(self, booking: Booking, now: datetime) -> BookingStatus:
        booking.status = BookingStatus.COMPLETED
        return BookingStatus.COMPLETED

    def mark_late(self, booking: Booking, now: datetime) -> BookingStatus:
        if now <= booking.end_time:
            raise InvalidStateTransitionError(
                "Booking has not passed its end_time yet."
            )
        booking.status = BookingStatus.LATE
        return BookingStatus.LATE

    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        raise InvalidStateTransitionError(
            "Cannot mark a checked-in booking as no_show."
        )


class LateState(BookingState):
    status = BookingStatus.LATE

    def check_out(self, booking: Booking, now: datetime) -> BookingStatus:
        booking.status = BookingStatus.COMPLETED
        return BookingStatus.COMPLETED

    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        raise InvalidStateTransitionError(
            "Late bookings cannot be marked no_show."
        )


class CompletedState(BookingState):
    status = BookingStatus.COMPLETED

    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        raise InvalidStateTransitionError("Booking is already completed.")


class CancelledState(BookingState):
    status = BookingStatus.CANCELLED

    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        raise InvalidStateTransitionError("Cancelled bookings cannot be marked no_show.")


class NoShowState(BookingState):
    status = BookingStatus.NO_SHOW

    def mark_no_show(
        self, booking: Booking, now: datetime, grace_minutes: int
    ) -> BookingStatus:
        raise InvalidStateTransitionError("Booking is already marked no_show.")


STATE_REGISTRY: dict[BookingStatus, BookingState] = {
    BookingStatus.CONFIRMED: ConfirmedState(),
    BookingStatus.CHECKED_IN: CheckedInState(),
    BookingStatus.LATE: LateState(),
    BookingStatus.COMPLETED: CompletedState(),
    BookingStatus.CANCELLED: CancelledState(),
    BookingStatus.NO_SHOW: NoShowState(),
}


def get_booking_state(status: BookingStatus) -> BookingState:
    """Resolve the State object corresponding to a BookingStatus."""
    return STATE_REGISTRY[status]
