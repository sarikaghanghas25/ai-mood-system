from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.models import User, MoodHistory
from app.schemas.mood_recommendation import (
    MoodRecommendationRequest
)
from app.services.gemini_mood import (
    analyse_mood
)
from app.services.recommendation_engine import (
    get_recommendations
)
from app.utils.security import (
    get_current_user
)


router = APIRouter(
    prefix="/api/mood",
    tags=["Mood & Recommendations"]
)

# How many of the user's own latest answers a new check-in learns from
CORRECTIONS_USED = 50


def user_corrections(db: Session, user_id: int) -> list[tuple[str, list[str]]]:
    """(text, moods) the user corrected, newest first. Never anyone else's."""
    entries = (
        db.query(MoodHistory)
        .filter(
            MoodHistory.user_id == user_id,
            MoodHistory.detected_moods.isnot(None),
        )
        .order_by(MoodHistory.created_at.desc(), MoodHistory.id.desc())
        .limit(CORRECTIONS_USED)
        .all()
    )

    return [(entry.text, entry.mood_list) for entry in entries if entry.corrected]


@router.post("/recommend")
def mood_and_recommend(
    request: MoodRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    ai_result = analyse_mood(
        request.text,
        user_corrections(db, current_user.id)
    )

    mood = ai_result["mood"]
    confidence = ai_result["confidence"]

    # Recommendations follow the main mood only
    recommendations = get_recommendations(
        mood,
        user_id=current_user.id,
    )

    mood_history = MoodHistory(
        user_id=current_user.id,
        text=request.text,
        mood=mood,
        moods=",".join(ai_result["moods"]),
        confidence=confidence
    )

    db.add(mood_history)
    db.commit()
    db.refresh(mood_history)

    return {
        # For "Was this right?" on the result card
        "history_id": mood_history.id,
        "mood": mood,
        "moods": ai_result["moods"],
        "confidence": confidence,
        "intensity": ai_result["intensity"],
        "explanation": ai_result["explanation"],
        "probabilities": ai_result["probabilities"],
        "related_emotions": ai_result["related_emotions"],
        # Which words led to each mood, for highlighting in the result
        "highlights": ai_result["highlights"],
        # "gemini", "local", or "you" for a sentence the user corrected before
        "source": ai_result["source"],
        "recommendations": recommendations
    }