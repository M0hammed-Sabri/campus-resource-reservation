from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.booking import Booking
from app.models.strike_log import StrikeLog
from app.models.user import User


@dataclass
class BookingEvent:
    """Domain event emitted when a booking undergoes a significant lifecycle change."""

    event_type: str
    booking: Booking
    occurred_at: datetime
    metadata: dict[str, Any] = field(default_factory=dict)


class BookingObserver(ABC):
    """Observer Pattern interface reacting to booking lifecycle events."""

    @abstractmethod
    def update(self, db: Session, event: BookingEvent) -> None:
        """Handle a published BookingEvent."""


class NoShowStrikeObserver(BookingObserver):
    """Applies idempotent strikes and temporary restrictions on no-show or late return."""

    def update(self, db: Session, event: BookingEvent) -> None:
        if event.event_type not in ("booking.no_show", "booking.late"):
            return

        booking = event.booking
        existing = db.scalar(
            select(StrikeLog).where(StrikeLog.booking_id == booking.id)
        )
        if existing is not None:
            return

        user = db.get(User, booking.user_id)
        if user is None:
            return

        user.no_show_strikes += 1
        reason = (
            f"Late equipment return for booking #{booking.id} (resource #{booking.resource_id})"
            if event.event_type == "booking.late"
            else f"No-show for booking #{booking.id} (resource #{booking.resource_id})"
        )
        strike_entry = StrikeLog(
            user_id=user.id,
            booking_id=booking.id,
            reason=reason,
            delta=1,
            created_at=event.occurred_at,
        )
        db.add(strike_entry)

        if user.no_show_strikes >= settings.strike_threshold:
            new_until = event.occurred_at + timedelta(days=settings.restriction_days)
            if user.restricted_until is None or new_until > user.restricted_until:
                user.restricted_until = new_until
            event.metadata["restricted_user_id"] = user.id


class BookingEventBus:
    """Subject/Publisher that notifies subscribed observers of booking events."""

    def __init__(self) -> None:
        self._observers: dict[str, list[BookingObserver]] = defaultdict(list)

    def subscribe(self, event_type: str, observer: BookingObserver) -> None:
        self._observers[event_type].append(observer)

    def publish(self, db: Session, event: BookingEvent) -> None:
        for observer in self._observers.get(event.event_type, []):
            observer.update(db, event)


def build_default_event_bus() -> BookingEventBus:
    """Create the default BookingEventBus wired with domain observers."""
    bus = BookingEventBus()
    strike_observer = NoShowStrikeObserver()
    bus.subscribe("booking.no_show", strike_observer)
    bus.subscribe("booking.late", strike_observer)
    return bus


booking_event_bus = build_default_event_bus()
