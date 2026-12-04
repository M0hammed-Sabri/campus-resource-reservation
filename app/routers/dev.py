from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.database import get_db, utc_now_naive
from app.models.booking import Booking
from app.models.enums import BookingStatus, UserRole
from app.models.user import User
from app.schemas.booking import BookingResponse, NoShowSweepResponse
from app.schemas.strike import UserStrikeStatusResponse
from app.services import booking_service, strike_service

router = APIRouter(prefix="/api/dev", tags=["Dev Simulation Tools"])


class ShiftBookingTimeRequest(BaseModel):
    target: str  # "check_in_window" | "past_grace" | "past_end_time"


@router.post("/bookings/{booking_id}/simulate-time", response_model=BookingResponse)
def simulate_booking_time(
    booking_id: int,
    payload: ShiftBookingTimeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Shift a booking's timestamps relative to now to simulate time-based rules."""
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if current_user.role != UserRole.STAFF and booking.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your booking.")

    if booking.status not in (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot simulate time on a '{booking.status.value}' booking; only active bookings can be simulated.",
        )

    now = utc_now_naive()
    duration = booking.end_time - booking.start_time

    if payload.target == "check_in_window":
        if booking.status != BookingStatus.CONFIRMED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only 'confirmed' bookings can be moved to the check-in window.",
            )
        booking.start_time = now
        booking.end_time = now + duration
    elif payload.target == "past_grace":
        if booking.status != BookingStatus.CONFIRMED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only 'confirmed' bookings can expire the check-in grace period.",
            )
        booking.start_time = now - timedelta(minutes=20)
        booking.end_time = booking.start_time + duration
    elif payload.target == "past_end_time":
        if booking.status != BookingStatus.CHECKED_IN:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Check in first before simulating an expired end time.",
            )
        booking.end_time = now - timedelta(minutes=10)
        booking.start_time = booking.end_time - duration
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="target must be 'check_in_window', 'past_grace', or 'past_end_time'.",
        )

    db.commit()
    db.refresh(booking)
    return BookingResponse.model_validate(booking)


@router.post("/run-sweep", response_model=NoShowSweepResponse)
def run_sweep(
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NoShowSweepResponse:
    """Trigger the no-show & room auto-checkout sweep immediately."""
    return booking_service.sweep_no_shows(db)


@router.post("/reset-my-strikes", response_model=UserStrikeStatusResponse)
def reset_my_strikes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserStrikeStatusResponse:
    """Reset the logged-in user's strikes during local dev/demo testing."""
    return strike_service.reset_user_strikes(
        db, current_user.id, reason="Dev simulator self-reset"
    )


@router.post("/reset-my-bookings")
def reset_my_bookings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Delete all bookings belonging to the logged-in user for quick re-testing."""
    result = db.execute(delete(Booking).where(Booking.user_id == current_user.id))
    db.commit()
    return {"deleted_count": int(result.rowcount or 0)}


@router.post("/bookings/{booking_id}/force-checkout", response_model=BookingResponse)
def force_checkout(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Dev shortcut: mark an active checked_in booking as completed (e.g. equipment return)."""
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if current_user.role != UserRole.STAFF and booking.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your booking.")
    if booking.status not in (BookingStatus.CHECKED_IN, BookingStatus.LATE):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only 'checked_in' or 'late' bookings can be checked out.",
        )
    booking.status = BookingStatus.COMPLETED
    db.commit()
    db.refresh(booking)
    return BookingResponse.model_validate(booking)
