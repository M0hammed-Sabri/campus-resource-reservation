from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import utc_now_naive
from app.models.booking import Booking, generate_check_in_code
from app.models.enums import BookingStatus, ResourceType, UserRole
from app.models.resource import Resource
from app.models.user import User
from app.patterns.booking_events import BookingEvent, booking_event_bus
from app.patterns.booking_policy import PolicyViolationError, get_policy_for_role
from app.patterns.booking_state import (
    CheckInWindowError,
    InvalidStateTransitionError,
    StatePermissionError,
    get_booking_state,
)
from app.schemas.booking import BookingCreate, EquipmentWarningResponse, NoShowSweepResponse


ACTIVE_BOOKING_STATUSES = (
    BookingStatus.CONFIRMED,
    BookingStatus.CHECKED_IN,
    BookingStatus.LATE,
)


def _ensure_owner_or_staff(booking: Booking, actor: User) -> None:
    if actor.role != UserRole.STAFF and booking.user_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access or modify this booking.",
        )


def _get_booking_or_404(db: Session, booking_id: int) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return booking


def sweep_no_shows(db: Session, *, now: datetime | None = None) -> NoShowSweepResponse:
    """Mark overdue confirmed bookings as no_show and emit domain events for strike tracking."""
    current_time = now or utc_now_naive()
    cutoff = current_time - timedelta(minutes=settings.no_show_grace_minutes)

    overdue_bookings = list(
        db.scalars(
            select(Booking).where(
                and_(
                    Booking.status == BookingStatus.CONFIRMED,
                    Booking.start_time < cutoff,
                )
            )
        ).all()
    )

    processed_ids: list[int] = []
    restricted_user_ids: set[int] = set()

    for booking in overdue_bookings:
        state = get_booking_state(booking.status)
        state.mark_no_show(
            booking, now=current_time, grace_minutes=settings.no_show_grace_minutes
        )
        event = BookingEvent(
            event_type="booking.no_show",
            booking=booking,
            occurred_at=current_time,
        )
        booking_event_bus.publish(db, event)
        processed_ids.append(booking.id)
        if "restricted_user_id" in event.metadata:
            restricted_user_ids.add(event.metadata["restricted_user_id"])

    if processed_ids:
        db.commit()

    # Auto-checkout labs and study rooms once their reservation end_time has passed;
    # equipment transitions to 'late' and triggers a strike + fee warning.
    ended_room_bookings = list(
        db.scalars(
            select(Booking)
            .join(Resource, Booking.resource_id == Resource.id)
            .where(
                and_(
                    Booking.status == BookingStatus.CHECKED_IN,
                    Booking.end_time < current_time,
                    Resource.resource_type.in_([ResourceType.LAB, ResourceType.STUDY_ROOM]),
                )
            )
        ).all()
    )
    for booking in ended_room_bookings:
        get_booking_state(booking.status).check_out(booking, current_time)

    late_equipment_bookings = list(
        db.scalars(
            select(Booking)
            .join(Resource, Booking.resource_id == Resource.id)
            .where(
                and_(
                    Booking.status == BookingStatus.CHECKED_IN,
                    Booking.end_time < current_time,
                    Resource.resource_type == ResourceType.EQUIPMENT,
                )
            )
        ).all()
    )
    for booking in late_equipment_bookings:
        get_booking_state(booking.status).mark_late(booking, current_time)
        event = BookingEvent(
            event_type="booking.late",
            booking=booking,
            occurred_at=current_time,
        )
        booking_event_bus.publish(db, event)
        if "restricted_user_id" in event.metadata:
            restricted_user_ids.add(event.metadata["restricted_user_id"])

    if ended_room_bookings or late_equipment_bookings:
        db.commit()

    return NoShowSweepResponse(
        processed_count=len(processed_ids),
        booking_ids=processed_ids,
        restricted_user_ids=sorted(restricted_user_ids),
    )


def create_booking(
    db: Session, user: User, payload: BookingCreate, *, now: datetime | None = None
) -> Booking:
    """Validate policy & time clashes, then persist a new confirmed booking."""
    if user.role == UserRole.STAFF:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff accounts manage resources and cannot book resources.",
        )

    current_time = now or utc_now_naive()
    sweep_no_shows(db, now=current_time)
    db.refresh(user)

    resource = db.get(Resource, payload.resource_id)
    if resource is None or not resource.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resource not found or currently inactive.",
        )

    if payload.room_number > resource.unit_count:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid room/unit number {payload.room_number}; '{resource.name}' only has {resource.unit_count} unit(s).",
        )

    active_count = len(
        db.scalars(
            select(Booking.id)
            .join(Resource, Booking.resource_id == Resource.id)
            .where(
                and_(
                    Booking.user_id == user.id,
                    Booking.status.in_(ACTIVE_BOOKING_STATUSES),
                    or_(
                        Booking.end_time > current_time,
                        Booking.status == BookingStatus.LATE,
                        and_(
                            Booking.status == BookingStatus.CHECKED_IN,
                            Resource.resource_type == ResourceType.EQUIPMENT,
                        ),
                    ),
                )
            )
        ).all()
    )

    try:
        policy = get_policy_for_role(user.role)
        policy.validate(
            user=user,
            start_time=payload.start_time,
            end_time=payload.end_time,
            active_booking_count=active_count,
            club_name=payload.club_name,
            now=current_time,
        )
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    # Serialize concurrent SQLite writers before checking for overlapping bookings.
    if db.bind is not None and db.bind.dialect.name == "sqlite" and not db.in_transaction():
        db.execute(text("BEGIN IMMEDIATE"))

    clashing = db.scalar(
        select(Booking).where(
            and_(
                Booking.resource_id == payload.resource_id,
                Booking.room_number == payload.room_number,
                Booking.status.in_(ACTIVE_BOOKING_STATUSES),
                Booking.start_time < payload.end_time,
                Booking.end_time > payload.start_time,
            )
        )
    )
    if clashing is not None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Time clash with existing booking #{clashing.id} "
                f"({clashing.start_time.isoformat()} to {clashing.end_time.isoformat()})."
            ),
        )

    if resource.resource_type == ResourceType.EQUIPMENT:
        unreturned = db.scalar(
            select(Booking).where(
                and_(
                    Booking.resource_id == payload.resource_id,
                    Booking.room_number == payload.room_number,
                    Booking.status.in_([BookingStatus.CHECKED_IN, BookingStatus.LATE]),
                    Booking.end_time <= current_time,
                )
            )
        )
        if unreturned is not None:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Equipment '{resource.name}' (Booking #{unreturned.id}) is currently "
                    "unreturned and awaiting staff check-out."
                ),
            )

    code = generate_check_in_code()
    while db.scalar(select(Booking.id).where(Booking.check_in_token == code)) is not None:
        code = generate_check_in_code()

    booking = Booking(
        user_id=user.id,
        resource_id=payload.resource_id,
        room_number=payload.room_number,
        club_name=payload.club_name.strip() if payload.club_name else None,
        purpose=payload.purpose.strip(),
        start_time=payload.start_time,
        end_time=payload.end_time,
        status=BookingStatus.CONFIRMED,
        check_in_token=code,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)
    return booking


def list_bookings(
    db: Session,
    actor: User,
    *,
    resource_id: int | None = None,
    status_filter: BookingStatus | None = None,
) -> list[Booking]:
    """List bookings scoped to caller unless caller is staff."""
    sweep_no_shows(db)

    stmt = select(Booking).options(joinedload(Booking.user))
    if actor.role != UserRole.STAFF:
        stmt = stmt.where(Booking.user_id == actor.id)
    if resource_id is not None:
        stmt = stmt.where(Booking.resource_id == resource_id)
    if status_filter is not None:
        stmt = stmt.where(Booking.status == status_filter)

    return list(db.scalars(stmt.order_by(Booking.start_time.desc())).all())


def get_booking(db: Session, booking_id: int, actor: User) -> Booking:
    sweep_no_shows(db)
    booking = _get_booking_or_404(db, booking_id)
    _ensure_owner_or_staff(booking, actor)
    return booking


def cancel_booking(db: Session, booking_id: int, actor: User) -> Booking:
    booking = _get_booking_or_404(db, booking_id)
    _ensure_owner_or_staff(booking, actor)

    state = get_booking_state(booking.status)
    try:
        state.cancel(booking)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    db.commit()
    db.refresh(booking)
    return booking


def check_in_booking(
    db: Session, booking_id: int, actor: User, *, now: datetime | None = None
) -> Booking:
    current_time = now or utc_now_naive()
    booking = _get_booking_or_404(db, booking_id)
    _ensure_owner_or_staff(booking, actor)

    state = get_booking_state(booking.status)
    try:
        state.check_in(booking, current_time, is_staff=(actor.role == UserRole.STAFF))
    except (InvalidStateTransitionError, CheckInWindowError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    db.commit()
    db.refresh(booking)
    return booking


def check_in_by_qr(
    db: Session, token: str, actor: User, *, now: datetime | None = None
) -> Booking:
    booking = db.scalar(select(Booking).where(Booking.check_in_token == token))
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Invalid QR check-in token."
        )
    return check_in_booking(db, booking.id, actor, now=now)


def toggle_check_in(
    db: Session, booking_id: int, actor: User, *, now: datetime | None = None
) -> Booking:
    current_time = now or utc_now_naive()
    booking = _get_booking_or_404(db, booking_id)
    _ensure_owner_or_staff(booking, actor)

    state = get_booking_state(booking.status)
    try:
        state.toggle_check_in(
            booking, current_time, is_staff=(actor.role == UserRole.STAFF)
        )
    except StatePermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (InvalidStateTransitionError, CheckInWindowError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    db.commit()
    db.refresh(booking)
    return booking


def check_out_booking(
    db: Session, booking_id: int, actor: User, *, now: datetime | None = None
) -> Booking:
    current_time = now or utc_now_naive()
    booking = _get_booking_or_404(db, booking_id)
    _ensure_owner_or_staff(booking, actor)

    resource = db.get(Resource, booking.resource_id)
    if (
        resource is not None
        and resource.resource_type == ResourceType.EQUIPMENT
        and actor.role != UserRole.STAFF
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only staff can check out equipment.",
        )

    state = get_booking_state(booking.status)
    try:
        state.check_out(booking, current_time)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    db.commit()
    db.refresh(booking)
    return booking


def flag_equipment_issue(
    db: Session,
    booking_id: int,
    *,
    issue_type: str,
    notes: str | None = None,
) -> Booking:
    """Staff-only: flag an equipment booking as damaged or unreturned."""
    booking = _get_booking_or_404(db, booking_id)
    resource = db.get(Resource, booking.resource_id)
    if resource is None or resource.resource_type != ResourceType.EQUIPMENT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Equipment issue warnings can only be applied to equipment bookings.",
        )

    booking.equipment_issue = issue_type
    booking.equipment_issue_notes = notes.strip() if notes else None
    db.commit()
    db.refresh(booking)
    return booking


def clear_equipment_issue(db: Session, booking_id: int) -> Booking:
    """Staff-only: release/clear an equipment issue flag after resolution."""
    booking = _get_booking_or_404(db, booking_id)
    booking.equipment_issue = None
    booking.equipment_issue_notes = None
    db.commit()
    db.refresh(booking)
    return booking


def get_user_equipment_warnings(
    db: Session, user_id: int, *, now: datetime | None = None
) -> list[EquipmentWarningResponse]:
    """Return active warnings for late/unreturned or staff-flagged damaged equipment."""
    current_time = now or utc_now_naive()
    sweep_no_shows(db, now=current_time)
    rows = db.execute(
        select(Booking, Resource)
        .join(Resource, Booking.resource_id == Resource.id)
        .where(
            and_(
                Booking.user_id == user_id,
                Resource.resource_type == ResourceType.EQUIPMENT,
                or_(
                    Booking.equipment_issue.is_not(None),
                    Booking.status == BookingStatus.LATE,
                    and_(
                        Booking.status == BookingStatus.CHECKED_IN,
                        Booking.end_time < current_time,
                    ),
                ),
            )
        )
        .order_by(Booking.end_time.desc())
    ).all()

    warnings: list[EquipmentWarningResponse] = []
    for booking, resource in rows:
        issue = booking.equipment_issue or "unreturned"
        if issue == "damaged":
            msg = (
                f"WARNING: Equipment '{resource.name}' (Booking #{booking.id}) was reported "
                "as damaged. You will be required to pay repair or replacement fees."
            )
        else:
            msg = (
                f"WARNING: Equipment '{resource.name}' (Booking #{booking.id}) is unreturned "
                "past its due time. Return it immediately or you will be required to pay "
                "replacement/late fees."
            )
        warnings.append(
            EquipmentWarningResponse(
                booking_id=booking.id,
                resource_id=resource.id,
                resource_name=resource.name,
                issue_type=issue,
                message=msg,
                notes=booking.equipment_issue_notes,
                due_time=booking.end_time,
            )
        )
    return warnings
