from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class StrikeLogResponse(BaseModel):
    id: int
    user_id: int
    booking_id: int | None
    reason: str
    delta: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserStrikeStatusResponse(BaseModel):
    user_id: int
    no_show_strikes: int
    strike_threshold: int
    is_restricted: bool
    restricted_until: datetime | None
    history: list[StrikeLogResponse]


class StrikeResetRequest(BaseModel):
    reason: str = Field(default="Staff strike reset", min_length=3, max_length=255)
