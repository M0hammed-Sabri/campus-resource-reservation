from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import BookingStatus, ResourceType


class ResourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    resource_type: ResourceType
    location: str = Field(min_length=2, max_length=150)
    capacity: int = Field(default=1, ge=1, le=500)
    unit_count: int = Field(default=1, ge=1, le=50)
    description: str | None = Field(default=None, max_length=1000)


class ResourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    resource_type: ResourceType | None = None
    location: str | None = Field(default=None, min_length=2, max_length=150)
    capacity: int | None = Field(default=None, ge=1, le=500)
    unit_count: int | None = Field(default=None, ge=1, le=50)
    description: str | None = Field(default=None, max_length=1000)
    is_active: bool | None = None


class ResourceResponse(BaseModel):
    id: int
    name: str
    resource_type: ResourceType
    location: str
    capacity: int
    unit_count: int
    description: str | None
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BookedSlot(BaseModel):
    booking_id: int
    room_number: int = 1
    start_time: datetime
    end_time: datetime
    status: BookingStatus


class ResourceAvailabilityResponse(BaseModel):
    resource_id: int
    resource_name: str
    date: str
    booked_slots: list[BookedSlot]
