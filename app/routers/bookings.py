from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, require_roles
from app.database import get_db
from app.models.enums import BookingStatus, UserRole
from app.models.user import User
from app.schemas.booking import (
    BookingCreate,
    BookingResponse,
    EquipmentIssueRequest,
    EquipmentWarningResponse,
    NoShowSweepResponse,
    QrCheckInRequest,
)
from app.services import booking_service

router = APIRouter(prefix="/api/bookings", tags=["Bookings & Check-In"])


@router.post("", response_model=BookingResponse, status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: BookingCreate,
    current_user: User = Depends(require_roles(UserRole.STUDENT, UserRole.CLUB_LEADER)),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Create a booking for students or club leaders after policy and time-clash checks."""
    booking = booking_service.create_booking(db, current_user, payload)
    return BookingResponse.model_validate(booking)


@router.get("", response_model=list[BookingResponse])
def list_bookings(
    resource_id: int | None = Query(default=None),
    status_filter: BookingStatus | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BookingResponse]:
    """List bookings owned by caller (or all bookings for staff)."""
    bookings = booking_service.list_bookings(
        db, current_user, resource_id=resource_id, status_filter=status_filter
    )
    return [BookingResponse.model_validate(b) for b in bookings]


@router.post("/check-in/qr", response_model=BookingResponse)
def check_in_with_qr(
    payload: QrCheckInRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Check in by scanning or submitting a booking's QR check_in_token."""
    booking = booking_service.check_in_by_qr(db, payload.check_in_token, current_user)
    return BookingResponse.model_validate(booking)


@router.post("/process-no-shows", response_model=NoShowSweepResponse)
def process_no_shows(
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> NoShowSweepResponse:
    """Staff-only: sweep overdue confirmed bookings to no_show and apply strikes."""
    return booking_service.sweep_no_shows(db)


@router.get("/warnings/me", response_model=list[EquipmentWarningResponse])
def get_my_equipment_warnings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EquipmentWarningResponse]:
    """Return unreturned or damaged equipment fee warnings for the current user."""
    return booking_service.get_user_equipment_warnings(db, current_user.id)


@router.get("/{booking_id}", response_model=BookingResponse)
def get_booking(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Get details (including QR check_in_token) for a booking."""
    booking = booking_service.get_booking(db, booking_id, current_user)
    return BookingResponse.model_validate(booking)


@router.patch("/{booking_id}/cancel", response_model=BookingResponse)
def cancel_booking(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Cancel a confirmed booking."""
    booking = booking_service.cancel_booking(db, booking_id, current_user)
    return BookingResponse.model_validate(booking)


@router.post("/{booking_id}/check-in", response_model=BookingResponse)
def check_in_booking(
    booking_id: int,
    current_user: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Staff-only manual check-in; students and club leaders must use QR code check-in."""
    booking = booking_service.check_in_booking(db, booking_id, current_user)
    return BookingResponse.model_validate(booking)


@router.patch("/{booking_id}/check-in-toggle", response_model=BookingResponse)
def toggle_check_in(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Toggle check-in status (owner/staff: confirmed -> checked_in; staff: checked_in -> confirmed)."""
    booking = booking_service.toggle_check_in(db, booking_id, current_user)
    return BookingResponse.model_validate(booking)


@router.post("/{booking_id}/check-out", response_model=BookingResponse)
def check_out_booking(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Complete a checked-in booking (checked_in -> completed)."""
    booking = booking_service.check_out_booking(db, booking_id, current_user)
    return BookingResponse.model_validate(booking)


@router.post("/{booking_id}/equipment-issue", response_model=BookingResponse)
def flag_equipment_issue(
    booking_id: int,
    payload: EquipmentIssueRequest,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Staff-only: flag an equipment booking as damaged or unreturned."""
    booking = booking_service.flag_equipment_issue(
        db, booking_id, issue_type=payload.issue_type, notes=payload.notes
    )
    return BookingResponse.model_validate(booking)


@router.delete("/{booking_id}/equipment-issue", response_model=BookingResponse)
def clear_equipment_issue(
    booking_id: int,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> BookingResponse:
    """Staff-only: release an equipment issue flag from a booking."""
    booking = booking_service.clear_equipment_issue(db, booking_id)
    return BookingResponse.model_validate(booking)
