from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.database import to_utc_naive
from app.models.enums import BookingStatus


class BookingCreate(BaseModel):
    resource_id: int
    room_number: int = Field(default=1, ge=1, le=50)
    start_time: datetime
    end_time: datetime
    purpose: str = Field(min_length=3, max_length=300)
    club_name: str | None = Field(default=None, max_length=150)

    @field_validator("start_time", "end_time", mode="after")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return to_utc_naive(value)

    @model_validator(mode="after")
    def validate_time_order(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be strictly after start_time")
        return self


class BookingResponse(BaseModel):
    id: int
    user_id: int
    user_email: str | None = None
    resource_id: int
    room_number: int = 1
    club_name: str | None
    purpose: str
    start_time: datetime
    end_time: datetime
    status: BookingStatus
    check_in_token: str
    checked_in_at: datetime | None
    equipment_issue: str | None = None
    equipment_issue_notes: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QrCheckInRequest(BaseModel):
    check_in_token: str = Field(min_length=6, max_length=64)


class EquipmentIssueRequest(BaseModel):
    issue_type: Literal["damaged", "unreturned"]
    notes: str | None = Field(default=None, max_length=300)


class EquipmentWarningResponse(BaseModel):
    booking_id: int
    resource_id: int
    resource_name: str
    issue_type: Literal["damaged", "unreturned"]
    message: str
    notes: str | None = None
    due_time: datetime


class NoShowSweepResponse(BaseModel):
    processed_count: int
    booking_ids: list[int]
    restricted_user_ids: list[int]
