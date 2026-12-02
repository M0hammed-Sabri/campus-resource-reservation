from datetime import date, datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, require_roles
from app.database import get_db, to_utc_naive
from app.models.enums import ResourceType, UserRole
from app.models.user import User
from app.schemas.resource import (
    ResourceAvailabilityResponse,
    ResourceCreate,
    ResourceResponse,
    ResourceUpdate,
)
from app.services import resource_service

router = APIRouter(prefix="/api/resources", tags=["Resources"])


@router.get("", response_model=list[ResourceResponse])
def list_resources(
    type: ResourceType | None = Query(default=None),
    min_capacity: int | None = Query(default=None, ge=1),
    search: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ResourceResponse]:
    """List campus resources with optional type, capacity, text, and free-window filters."""
    allow_inactive = include_inactive and current_user.role == UserRole.STAFF
    avail_start = to_utc_naive(start_time) if start_time is not None else None
    avail_end = to_utc_naive(end_time) if end_time is not None else None
    resources = resource_service.list_resources(
        db,
        resource_type=type,
        min_capacity=min_capacity,
        search=search,
        include_inactive=allow_inactive,
        available_start=avail_start,
        available_end=avail_end,
    )
    return [ResourceResponse.model_validate(r) for r in resources]


@router.get("/{resource_id}", response_model=ResourceResponse)
def get_resource(
    resource_id: int,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResourceResponse:
    """Fetch a single resource by ID."""
    resource = resource_service.get_resource_or_404(db, resource_id)
    return ResourceResponse.model_validate(resource)


@router.get("/{resource_id}/availability", response_model=ResourceAvailabilityResponse)
def get_resource_availability(
    resource_id: int,
    target_date: date = Query(alias="date"),
    room_number: int | None = Query(default=None, ge=1),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResourceAvailabilityResponse:
    """Return booked slots for a resource on the requested UTC calendar date."""
    return resource_service.get_resource_availability(
        db, resource_id, target_date, room_number=room_number
    )


@router.post("", response_model=ResourceResponse, status_code=status.HTTP_201_CREATED)
def create_resource(
    payload: ResourceCreate,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> ResourceResponse:
    """Staff-only: add a lab, study room, or equipment item to the catalog."""
    resource = resource_service.create_resource(db, payload)
    return ResourceResponse.model_validate(resource)


@router.patch("/{resource_id}", response_model=ResourceResponse)
def update_resource(
    resource_id: int,
    payload: ResourceUpdate,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> ResourceResponse:
    """Staff-only: update resource details or active state."""
    resource = resource_service.update_resource(db, resource_id, payload)
    return ResourceResponse.model_validate(resource)


@router.delete("/{resource_id}", response_model=ResourceResponse)
def delete_resource(
    resource_id: int,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> ResourceResponse:
    """Staff-only: soft-deactivate a resource so historical bookings remain intact."""
    resource = resource_service.deactivate_resource(db, resource_id)
    return ResourceResponse.model_validate(resource)
