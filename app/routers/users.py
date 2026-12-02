from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, require_roles
from app.database import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import UserResponse, UserRoleUpdate
from app.schemas.strike import (
    StrikeResetByEmailRequest,
    StrikeResetRequest,
    UserStrikeStatusResponse,
)
from app.services import strike_service

router = APIRouter(prefix="/api/users", tags=["Users & Strikes"])


@router.get("/me/strikes", response_model=UserStrikeStatusResponse)
def get_my_strikes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserStrikeStatusResponse:
    """Return the current user's no-show strike count, restriction status, and history."""
    return strike_service.get_user_strike_status(db, current_user.id)


@router.get("/{user_id}/strikes", response_model=UserStrikeStatusResponse)
def get_user_strikes(
    user_id: int,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> UserStrikeStatusResponse:
    """Staff-only view of a user's no-show strike history."""
    return strike_service.get_user_strike_status(db, user_id)


@router.post("/{user_id}/strikes/reset", response_model=UserStrikeStatusResponse)
def reset_user_strikes(
    user_id: int,
    payload: StrikeResetRequest = StrikeResetRequest(),
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> UserStrikeStatusResponse:
    """Staff-only endpoint to reset a user's strikes and lift booking restrictions."""
    return strike_service.reset_user_strikes(db, user_id, reason=payload.reason)


@router.post("/strikes/reset-by-email", response_model=UserStrikeStatusResponse)
def reset_user_strikes_by_email(
    payload: StrikeResetByEmailRequest,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> UserStrikeStatusResponse:
    """Staff-only endpoint to reset a user's strikes by email."""
    return strike_service.reset_user_strikes_by_email(
        db, payload.email, reason=payload.reason
    )


@router.patch("/{user_id}/role", response_model=UserResponse)
def update_user_role(
    user_id: int,
    payload: UserRoleUpdate,
    _: User = Depends(require_roles(UserRole.STAFF)),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Staff-only endpoint to promote or update a user's role."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.role = payload.role
    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)
