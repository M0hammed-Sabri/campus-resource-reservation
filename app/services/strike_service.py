from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import utc_now_naive
from app.models.strike_log import StrikeLog
from app.models.user import User
from app.schemas.strike import UserStrikeStatusResponse
from app.services.booking_service import sweep_no_shows


def get_user_strike_status(
    db: Session, user_id: int, *, now: datetime | None = None
) -> UserStrikeStatusResponse:
    """Evaluate overdue no-shows and return a user's current strike & restriction state."""
    current_time = now or utc_now_naive()
    sweep_no_shows(db, now=current_time)

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    history = list(
        db.scalars(
            select(StrikeLog)
            .where(StrikeLog.user_id == user_id)
            .order_by(StrikeLog.created_at.desc(), StrikeLog.id.desc())
        ).all()
    )
    is_restricted = user.restricted_until is not None and user.restricted_until > current_time
    return UserStrikeStatusResponse(
        user_id=user.id,
        no_show_strikes=user.no_show_strikes,
        strike_threshold=settings.strike_threshold,
        is_restricted=is_restricted,
        restricted_until=user.restricted_until,
        history=history,
    )


def reset_user_strikes(
    db: Session, user_id: int, *, reason: str, now: datetime | None = None
) -> UserStrikeStatusResponse:
    """Reset a user's strike count to zero and lift any active booking restriction."""
    current_time = now or utc_now_naive()
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    previous_strikes = user.no_show_strikes
    user.no_show_strikes = 0
    user.restricted_until = None

    if previous_strikes > 0:
        db.add(
            StrikeLog(
                user_id=user.id,
                booking_id=None,
                reason=reason,
                delta=-previous_strikes,
                created_at=current_time,
            )
        )

    db.commit()
    return get_user_strike_status(db, user_id, now=current_time)


def reset_user_strikes_by_email(
    db: Session, email: str, *, reason: str, now: datetime | None = None
) -> UserStrikeStatusResponse:
    """Reset a user's strikes looked up by normalized email."""
    normalized = email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return reset_user_strikes(db, user.id, reason=reason, now=now)
