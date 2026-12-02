from datetime import datetime
import secrets

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, utc_now_naive
from app.models.enums import BookingStatus


def generate_check_in_code() -> str:
    """Generate a 6-digit numeric check-in code."""
    return f"{secrets.randbelow(1_000_000):06d}"


class Booking(Base):
    """Resource reservation with time range, QR check-in token, and lifecycle status."""

    __tablename__ = "bookings"
    __table_args__ = (
        Index("ix_bookings_resource_window", "resource_id", "start_time", "end_time"),
        Index("ix_bookings_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    room_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    club_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    purpose: Mapped[str] = mapped_column(String(300), nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[BookingStatus] = mapped_column(
        Enum(BookingStatus, native_enum=False, values_callable=lambda e: [m.value for m in e]),
        default=BookingStatus.CONFIRMED,
        nullable=False,
    )
    check_in_token: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, default=generate_check_in_code
    )
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    equipment_issue: Mapped[str | None] = mapped_column(String(32), nullable=True)
    equipment_issue_notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now_naive, nullable=False)

    user = relationship("User", back_populates="bookings")
    resource = relationship("Resource", back_populates="bookings")
    strike_log = relationship("StrikeLog", back_populates="booking", uselist=False)

    @property
    def user_email(self) -> str | None:
        return self.user.email if self.user is not None else None
