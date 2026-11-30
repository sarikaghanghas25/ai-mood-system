"""
"Was this mood right?": saving the user's answer and learning from it. Uses a
temporary database and a faked Gemini:

    cd backend && venv/bin/python -m unittest tests.test_mood_feedback -v
"""

import json
import logging
import os
import tempfile
import unittest
from unittest.mock import patch

# The chat tests point the settings at their fake Gemini server before the app
# is first imported; loading them first keeps that true in any order
from tests import test_gemini_chat  # noqa: F401
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import database
from app.services import gemini_mood
from main import app

SENTENCE = "abhi sir board p ques kra rhe the lakin mera number ni aaya m bch gyi"


class MoodFeedbackTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.folder = tempfile.TemporaryDirectory()
        engine = create_engine(
            f"sqlite:///{os.path.join(self.folder.name, 'test.db')}",
            connect_args={"check_same_thread": False},
        )
        database.Base.metadata.create_all(bind=engine)
        sessions = sessionmaker(bind=engine, autoflush=False)

        def temporary_db():
            db = sessions()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[database.get_db] = temporary_db
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(engine.dispose)

        patcher = patch.object(settings, "GEMINI_API_KEY", "")
        patcher.start()
        self.addCleanup(patcher.stop)
        gemini_mood._paused_until = 0
        gemini_mood._resting_until.clear()

        self.client = TestClient(app)
        self.me = self.sign_up("me@example.com")

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def sign_up(self, email):
        details = {"name": "Test User", "email": email, "password": "Pass1234"}
        self.client.post("/api/auth/register", json=details)
        token = self.client.post("/api/auth/login", json=details).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def check_in(self, text=SENTENCE, who=None):
        response = self.client.post("/api/mood/recommend", json={"text": text}, headers=who or self.me)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def answer(self, history_id, moods, who=None):
        return self.client.patch(
            f"/api/mood/history/{history_id}", json={"moods": moods}, headers=who or self.me
        )

    def history(self):
        return self.client.get("/api/mood/history", headers=self.me).json()

    def test_correction_changes_history(self):
        first = self.check_in()
        response = self.answer(first["history_id"], ["happy", "anxious"])

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["corrected"])
        self.assertTrue(response.json()["recommendations"])
        entry = self.history()[0]
        self.assertEqual((entry["mood"], entry["moods"]), ("happy", ["happy", "anxious"]))
        self.assertEqual((entry["corrected"], entry["confidence"]), (True, 0.65))

    def test_the_order_picked_decides_the_main_mood_and_its_share(self):
        history_id = self.check_in()["history_id"]
        first = self.answer(history_id, ["anxious", "happy", "tired"]).json()
        swapped = self.answer(history_id, ["happy", "anxious"]).json()
        single = self.answer(history_id, ["angry"]).json()  # not the detected "sad"

        self.assertEqual((first["mood"], first["confidence"]), ("anxious", 0.5))
        shares = [first["probabilities"][mood] for mood in ("anxious", "happy", "tired", "sad")]
        self.assertEqual(shares, [0.5, 0.3, 0.2, 0.0])
        self.assertEqual((swapped["moods"], swapped["confidence"]), (["happy", "anxious"], 0.65))
        self.assertEqual(single["confidence"], 1.0)
        self.assertEqual(self.history()[0]["moods"], ["angry"])

        again = self.check_in()
        self.assertEqual((again["source"], again["confidence"]), ("you", 1.0))

    def test_confirming_keeps_the_score(self):
        first = self.check_in()
        response = self.answer(first["history_id"], first["moods"])

        self.assertFalse(response.json()["corrected"])
        self.assertEqual(response.json()["confidence"], first["confidence"])

    def test_going_back_to_the_detected_mood_is_no_longer_a_correction(self):
        first = self.check_in()
        self.answer(first["history_id"], ["happy"])
        response = self.answer(first["history_id"], first["moods"])

        self.assertFalse(response.json()["corrected"])

    def test_only_valid_moods(self):
        history_id = self.check_in()["history_id"]

        for moods in ([], ["joyful"], ["neutral", "sad"], ["happy", "sad", "angry", "tired"]):
            self.assertEqual(self.answer(history_id, moods).status_code, 422, moods)

    def test_nobody_else_can_answer_or_learn_from_it(self):
        history_id = self.check_in()["history_id"]
        other = self.sign_up("other@example.com")

        self.assertEqual(self.answer(history_id, ["happy"], who=other).status_code, 404)
        self.answer(history_id, ["happy"])
        self.assertNotEqual(self.check_in(who=other)["source"], "you")

    def test_same_sentence_gets_the_users_answer_next_time(self):
        self.answer(self.check_in()["history_id"], ["happy"])
        again = self.check_in(SENTENCE.upper() + "!!")

        self.assertEqual((again["source"], again["moods"]), ("you", ["happy"]))
        # The newest answer wins
        self.answer(again["history_id"], ["anxious"])
        self.assertEqual(self.check_in()["moods"], ["anxious"])

    def test_hindi_words_that_differ_only_in_vowel_signs_stay_different(self):
        self.assertNotEqual(gemini_mood.same_text("आज कम है"), gemini_mood.same_text("आज काम है"))
        self.assertEqual(gemini_mood.same_text("आज काम है।"), gemini_mood.same_text("आज  काम है"))

    def test_gemini_sees_my_answers_as_examples_but_never_crisis_messages(self):
        self.answer(self.check_in()["history_id"], ["happy"])
        self.answer(self.check_in("I want to kill myself")["history_id"], ["tired"])
        reply = {"candidates": [{"content": {"parts": [{"text": json.dumps(
            {"moods": ["happy"], "scores": {"happy": 90}}
        )}]}}]}

        with patch.object(settings, "GEMINI_API_KEY", "fake-key"), \
                patch.object(gemini_mood, "_post", return_value=reply) as post:
            self.check_in("teacher ne aaj mujhse sawal nahi pucha")

        instructions = post.call_args.args[1]["systemInstruction"]["parts"][0]["text"]
        self.assertIn(SENTENCE, instructions)
        self.assertNotIn("kill myself", instructions)

    def test_old_database_gets_the_new_column(self):
        engine = create_engine(f"sqlite:///{os.path.join(self.folder.name, 'old.db')}")
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE mood_history (id INTEGER PRIMARY KEY, mood VARCHAR(50))"))

        with patch.object(database, "engine", engine):
            database.add_missing_columns()

        names = {column["name"] for column in inspect(engine).get_columns("mood_history")}
        self.assertLessEqual({"moods", "detected_moods"}, names)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
