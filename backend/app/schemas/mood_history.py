from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.mood_model import MOODS


class MoodHistoryResponse(BaseModel):
    id: int
    text: str
    mood: str
    # All detected moods, e.g. ["sad", "anxious"]
    moods: list[str] = Field(validation_alias="mood_list")
    confidence: float
    created_at: datetime
    # The user changed the detected moods
    corrected: bool = False

    model_config = ConfigDict(from_attributes=True)


class MoodCorrectionRequest(BaseModel):
    """The moods the user says were right, main mood first."""
    moods: list[str] = Field(min_length=1, max_length=3)

    @field_validator("moods")
    @classmethod
    def known_moods(cls, moods):
        moods = list(dict.fromkeys(mood.strip().lower() for mood in moods))

        if any(mood not in MOODS for mood in moods):
            raise ValueError(f"Moods must be from: {', '.join(MOODS)}")

        if "neutral" in moods and len(moods) > 1:
            raise ValueError("Neutral can't be combined with other moods")

        return moods
