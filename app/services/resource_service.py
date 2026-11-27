from datetime import date, datetime, time, timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models.booking import Booking
from app.models.enums import BookingStatus, ResourceType
from app.models.resource import Resource
from app.schemas.resource import BookedSlot, ResourceAvailabilityResponse, ResourceCreate, ResourceUpdate


ACTIVE_BOOKING_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.CHECKED_IN)


def list_resources(
    db: Session,
    *,
    resource_type: ResourceType | None = None,
    min_capacity: int | None = None,
    search: str | None = None,
    include_inactive: bool = False,
    available_start: datetime | None = None,
    available_end: datetime | None = None,
) -> list[Resource]:
    """List resources with optional filtering by type, capacity, text, and free time window."""
    stmt = select(Resource)
    if not include_inactive:
        stmt = stmt.where(Resource.is_active.is_(True))
    if resource_type is not None:
        stmt = stmt.where(Resource.resource_type == resource_type)
    if min_capacity is not None:
        stmt = stmt.where(Resource.capacity >= min_capacity)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(Resource.name.ilike(pattern) | Resource.location.ilike(pattern))

    if (available_start is None) != (available_end is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both start_time and end_time must be provided together to filter availability.",
        )

    if available_start is not None and available_end is not None:
        if available_end <= available_start:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="end_time must be strictly after start_time.",
            )
        clashing_resource_ids = select(Booking.resource_id).where(
            and_(
                Booking.status.in_(ACTIVE_BOOKING_STATUSES),
                Booking.start_time < available_end,
                Booking.end_time > available_start,
            )
        )
        stmt = stmt.where(Resource.id.not_in(clashing_resource_ids))

    return list(db.scalars(stmt.order_by(Resource.resource_type, Resource.name)).all())


def get_resource_or_404(db: Session, resource_id: int) -> Resource:
    resource = db.get(Resource, resource_id)
    if resource is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
    return resource


def create_resource(db: Session, payload: ResourceCreate) -> Resource:
    resource = Resource(**payload.model_dump())
    db.add(resource)
    db.commit()
    db.refresh(resource)
    return resource


def update_resource(db: Session, resource_id: int, payload: ResourceUpdate) -> Resource:
    resource = get_resource_or_404(db, resource_id)
    for field_name, value in payload.model_dump(exclude_unset=True).items():
        setattr(resource, field_name, value)
    db.commit()
    db.refresh(resource)
    return resource


def deactivate_resource(db: Session, resource_id: int) -> Resource:
    resource = get_resource_or_404(db, resource_id)
    resource.is_active = False
    db.commit()
    db.refresh(resource)
    return resource


def get_resource_availability(
    db: Session, resource_id: int, target_date: date
) -> ResourceAvailabilityResponse:
    """Return active bookings intersecting the requested UTC calendar date."""
    resource = get_resource_or_404(db, resource_id)
    day_start = datetime.combine(target_date, time.min)
    day_end = day_start + timedelta(days=1)

    bookings = db.scalars(
        select(Booking)
        .where(
            and_(
                Booking.resource_id == resource_id,
                Booking.status.in_(ACTIVE_BOOKING_STATUSES),
                Booking.start_time < day_end,
                Booking.end_time > day_start,
            )
        )
        .order_by(Booking.start_time)
    ).all()

    slots = [
        BookedSlot(
            booking_id=b.id,
            start_time=b.start_time,
            end_time=b.end_time,
            status=b.status,
        )
        for b in bookings
    ]
    return ResourceAvailabilityResponse(
        resource_id=resource.id,
        resource_name=resource.name,
        date=target_date.isoformat(),
        booked_slots=slots,
    )
