from datetime import datetime

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Text,
    DateTime,
    ForeignKey
)
from sqlalchemy.orm import relationship

from app.database.database import Base


class MoodHistory(Base):
    __tablename__ = "mood_history"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    user_id = Column(
        Integer,
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )

    text = Column(
        Text,
        nullable=False
    )

    mood = Column(
        String(50),
        nullable=False
    )

    # Every detected mood, comma separated: "sad,anxious".
    # Empty for rows saved before mixed moods existed.
    moods = Column(
        String(100),
        nullable=True
    )

    # What was detected, kept once the user has said whether it was right
    # (then "mood" and "moods" hold the user's answer). Empty until then.
    detected_moods = Column(
        String(100),
        nullable=True
    )

    confidence = Column(
        Float,
        nullable=False
    )

    created_at = Column(
        DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    user = relationship(
        "User",
        back_populates="mood_history"
    )

    @property
    def mood_list(self):
        """All moods as a list; old rows fall back to the single mood."""
        if self.moods:
            return self.moods.split(",")

        return [self.mood] if self.mood else []

    @property
    def corrected(self):
        """True when the user changed the moods that were detected."""
        if not self.detected_moods:
            return False

        # A different order is a change too: the main mood comes first
        return self.detected_moods.split(",") != self.mood_list
