from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.ai.mood_model import choice_probabilities
from app.database.database import get_db
from app.models import User, MoodHistory
from app.schemas.mood_history import MoodCorrectionRequest, MoodHistoryResponse
from app.services.recommendation_engine import get_recommendations
from app.utils.security import get_current_user


router = APIRouter(
    prefix="/api/mood",
    tags=["Mood History"]
)


# ---------------------------------------------------------
# Mood History
# ---------------------------------------------------------

@router.get(
    "/history",
    response_model=list[MoodHistoryResponse]
)
def get_mood_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    history = (
        db.query(MoodHistory)
        .filter(MoodHistory.user_id == current_user.id)
        .order_by(MoodHistory.created_at.desc())
        .all()
    )

    return history


# ---------------------------------------------------------
# "Was this right?" - the user's own answer
# ---------------------------------------------------------

@router.patch("/history/{history_id}")
def correct_mood_history_entry(
    history_id: int,
    request: MoodCorrectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # Only the owner's entry; someone else's id looks like "not found"
    entry = (
        db.query(MoodHistory)
        .filter(
            MoodHistory.id == history_id,
            MoodHistory.user_id == current_user.id,
        )
        .first()
    )

    if entry is None:
        raise HTTPException(
            status_code=404,
            detail="Mood history entry not found"
        )

    # Keep the first detection, however often the answer is changed
    if not entry.detected_moods:
        entry.detected_moods = ",".join(entry.mood_list)

    # The order matters: the first mood picked is the main one
    changed = request.moods != entry.mood_list
    entry.mood = request.moods[0]
    entry.moods = ",".join(request.moods)
    probabilities = choice_probabilities(request.moods)

    # A detector's score would describe the old answer
    if changed:
        entry.confidence = probabilities[entry.mood]

    db.commit()
    db.refresh(entry)

    return {
        "mood": entry.mood,
        "moods": entry.mood_list,
        "confidence": entry.confidence,
        "corrected": entry.corrected,
        # Only meaningful for a changed answer; a confirmed one keeps its scores
        "probabilities": probabilities,
        "recommendations": get_recommendations(entry.mood, user_id=current_user.id),
    }


# ---------------------------------------------------------
# Delete Mood History
# ---------------------------------------------------------

@router.delete("/history/{history_id}")
def delete_mood_history_entry(
    history_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # Only the owner's entry; someone else's id looks like "not found"
    entry = (
        db.query(MoodHistory)
        .filter(
            MoodHistory.id == history_id,
            MoodHistory.user_id == current_user.id,
        )
        .first()
    )

    if entry is None:
        raise HTTPException(
            status_code=404,
            detail="Mood history entry not found"
        )

    db.delete(entry)
    db.commit()

    return {"deleted": 1}


@router.delete("/history")
def clear_mood_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    deleted = (
        db.query(MoodHistory)
        .filter(MoodHistory.user_id == current_user.id)
        .delete()
    )

    db.commit()

    return {"deleted": deleted}


# ---------------------------------------------------------
# Mood Trend
# ---------------------------------------------------------

@router.get("/trend")
def get_mood_trend(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    history = (
        db.query(MoodHistory)
        .filter(MoodHistory.user_id == current_user.id)
        .order_by(MoodHistory.created_at.asc())
        .all()
    )

    mood_scores = {
        "sad": 1,
        "angry": 2,
        "stressed": 2,
        "tired": 3,
        "neutral": 4,
        "happy": 5,
    }

    trend = []

    for item in history:
        mood = item.mood.lower() if item.mood else "neutral"

        trend.append({
            "id": item.id,
            "date": item.created_at,
            "mood": mood,
            "moods": item.mood_list,
            "score": mood_scores.get(mood, 4),
            "confidence": item.confidence,
        })

    # Counts every mood of a mixed entry ("sad,anxious" adds to both)
    mood_counts = Counter(
        detected.lower()
        for item in trend
        for detected in item["moods"]
    )

    return {
        "total_records": len(trend),
        "trend": trend,
        "mood_counts": dict(mood_counts),
    }


# ---------------------------------------------------------
# Smart Mood Insights
# ---------------------------------------------------------

@router.get("/insights")
def get_mood_insights(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    history = (
        db.query(MoodHistory)
        .filter(MoodHistory.user_id == current_user.id)
        .order_by(MoodHistory.created_at.asc())
        .all()
    )

    # No mood history
    if not history:
        return {
            "total_records": 0,
            "dominant_mood": None,
            "average_score": 0,
            "trend_direction": "stable",
            "insights": [
                "Start analyzing your mood to generate personalized insights."
            ]
        }

    mood_scores = {
        "sad": 1,
        "angry": 2,
        "stressed": 2,
        "tired": 3,
        "neutral": 4,
        "happy": 5,
    }

    moods = [
        item.mood.lower()
        for item in history
        if item.mood
    ]

    # Count moods
    mood_counts = Counter(moods)

    # Most frequent mood
    dominant_mood = mood_counts.most_common(1)[0][0]

    # Average mood score
    scores = [
        mood_scores.get(mood, 4)
        for mood in moods
    ]

    average_score = round(
        sum(scores) / len(scores),
        2
    )

    # -----------------------------------------------------
    # Determine mood trend
    # -----------------------------------------------------

    if len(scores) < 2:
        trend_direction = "stable"
    else:
        recent_scores = scores[-3:]
        previous_scores = scores[:-3]

        recent_average = (
            sum(recent_scores) / len(recent_scores)
        )

        if previous_scores:
            previous_average = (
                sum(previous_scores) / len(previous_scores)
            )
        else:
            previous_average = recent_average

        difference = recent_average - previous_average

        if difference > 0.3:
            trend_direction = "improving"
        elif difference < -0.3:
            trend_direction = "declining"
        else:
            trend_direction = "stable"

    # -----------------------------------------------------
    # Generate insights
    # -----------------------------------------------------

    insights = []

    # Dominant mood insight
    if dominant_mood == "happy":
        insights.append(
            "Happy mood is your most frequent mood. "
            "Keep doing activities that support your positive energy."
        )

    elif dominant_mood == "sad":
        insights.append(
            "Sad mood appears frequently in your recent records. "
            "Consider talking with someone you trust and taking time to relax."
        )

    elif dominant_mood == "angry":
        insights.append(
            "Anger appears frequently in your mood history. "
            "Taking short breaks and practicing slow breathing may help."
        )

    elif dominant_mood == "stressed":
        insights.append(
            "Stress appears frequently in your mood history. "
            "Consider taking regular breaks, walking, or practicing relaxation."
        )

    elif dominant_mood == "tired":
        insights.append(
            "Tired mood appears frequently. "
            "Make time for rest, hydration, and reducing screen time."
        )

    else:
        insights.append(
            "Your mood history shows a balanced pattern."
        )

    # Trend insight
    if trend_direction == "improving":
        insights.append(
            "Your recent mood trend is improving compared with your earlier records."
        )

    elif trend_direction == "declining":
        insights.append(
            "Your recent mood trend is lower than your earlier records. "
            "Consider focusing on rest and activities that help you feel better."
        )

    else:
        insights.append(
            "Your recent mood trend is relatively stable."
        )

    # Positive mood frequency
    happy_count = mood_counts.get("happy", 0)

    if happy_count > 0:
        happy_percentage = round(
            (happy_count / len(moods)) * 100,
            1
        )

        insights.append(
            f"Happy mood was detected in {happy_percentage}% "
            "of your recorded mood entries."
        )

    # Stress-related insight
    stress_count = (
        mood_counts.get("stressed", 0)
        + mood_counts.get("angry", 0)
    )

    if stress_count >= 2:
        insights.append(
            "You have had multiple stress or anger related entries. "
            "Try adding short relaxation breaks to your routine."
        )

    return {
        "total_records": len(history),
        "dominant_mood": dominant_mood,
        "average_score": average_score,
        "trend_direction": trend_direction,
        "mood_counts": dict(mood_counts),
        "insights": insights,
    }