"""
Mood check-ins read by Gemini, with the local model as the backup. Gemini is
faked, so no key or internet is needed:

    cd backend && venv/bin/python -m unittest tests.test_gemini_mood -v
"""

import json
import logging
import time
import unittest
import urllib.error
from unittest.mock import patch

# The chat tests point the settings at their fake Gemini server before the app
# is first imported; loading them first keeps that true in any order
from tests import test_gemini_chat  # noqa: F401
from app.config import settings
from app.services import gemini_mood

CAT = "a person tried to kill my cat but now i bought a new cat and its cuter"


def answer(moods=("happy",), scores=None, words=(), reason="Nayi billi se khushi hui."):
    payload = {
        "moods": list(moods),
        "scores": scores if scores is not None else {mood: 90 for mood in moods},
        "words": list(words),
        "reason": reason,
    }
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}


class GeminiMoodTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        gemini_mood._paused_until = 0
        gemini_mood._resting_until.clear()
        for name, value in (("GEMINI_API_KEY", "fake-key"), ("GEMINI_MOOD", True), ("GEMINI_MOOD_TIMEOUT", 2)):
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def analyse(self, text, reply=None, **kwargs):
        with patch.object(gemini_mood, "_post", return_value=reply, **kwargs) as post:
            return gemini_mood.analyse_mood(text), post

    def test_gemini_answer_is_used(self):
        reply = answer(["happy"], {"happy": 85, "sad": 20}, [{"word": "cuter", "mood": "happy"}])
        result, post = self.analyse(CAT, reply)

        self.assertEqual(result["source"], "gemini")
        self.assertEqual(result["moods"], ["happy"])
        self.assertEqual(result["confidence"], 0.85)
        self.assertEqual(result["probabilities"]["sad"], 0.2)
        self.assertEqual(result["explanation"], "Nayi billi se khushi hui.")
        self.assertEqual([w["text"] for w in result["highlights"] if w["mood"]], ["cuter"])
        self.assertEqual(post.call_args.args[1]["contents"][0]["parts"][0]["text"], CAT)

    def test_local_model_when_gemini_fails(self):
        result, _ = self.analyse("I am very happy today", None)

        self.assertEqual(result["source"], "local")
        self.assertEqual(result["mood"], "happy")

    def test_local_model_when_answer_is_not_usable(self):
        for reply in (
            {"candidates": []},
            {"candidates": [{"content": {"parts": [{"text": "happy!"}]}}]},
            answer(["joyful"]),
            answer(["happy"], {"happy": 0}),
            answer(["happy"], "high"),
        ):
            result, _ = self.analyse("I am very happy today", reply)
            self.assertEqual(result["source"], "local", reply)

    def refuse(self, code):
        return urllib.error.HTTPError("url", code, "no", {}, None)

    def test_next_model_is_tried_and_the_refusing_one_rests(self):
        replies = [self.refuse(429), answer(), answer()]
        result, post = self.analyse("I am very happy today", side_effect=replies)
        self.assertEqual(result["source"], "gemini")
        first, second = [call.args[0] for call in post.call_args_list]
        self.assertNotEqual(first, second)

        with patch.object(gemini_mood, "_post", return_value=answer()) as again:
            gemini_mood.analyse_mood("I am very happy today")
        self.assertEqual(again.call_args.args[0], second)

    def test_an_overloaded_model_rests_much_less_than_one_out_of_quota(self):
        rests = []
        for code in (503, 429):
            gemini_mood._resting_until.clear()
            self.analyse("I am very happy today", side_effect=[self.refuse(code), answer()])
            rests.append(max(gemini_mood._resting_until.values()) - time.time())

        self.assertLessEqual(rests[0], gemini_mood.BUSY_SECONDS)
        self.assertGreater(rests[1], gemini_mood.BUSY_SECONDS)

    def test_refused_key_is_not_tried_on_other_models(self):
        result, post = self.analyse("I am very happy today", side_effect=self.refuse(403))
        self.assertEqual(result["source"], "local")
        self.assertEqual(post.call_count, 1)

    def test_neutral_stands_alone_and_three_moods_at_most(self):
        parsed = gemini_mood.parse_answer(json.dumps({
            "moods": ["sad", "neutral", "sad", "angry", "tired", "happy"],
            "scores": {"sad": 140, "angry": -5},
        }))

        self.assertEqual(parsed["moods"], ["sad", "angry", "tired"])
        self.assertEqual((parsed["scores"]["sad"], parsed["scores"]["angry"]), (1.0, 0.0))

    def test_nothing_is_sent_without_a_key_or_when_switched_off(self):
        for name, value in (("GEMINI_API_KEY", ""), ("GEMINI_MOOD", False)):
            with patch.object(settings, name, value):
                result, post = self.analyse("I am very happy today", answer())
            self.assertEqual(result["source"], "local")
            post.assert_not_called()

    def test_self_harm_message_is_never_sent(self):
        result, post = self.analyse("I want to kill myself", answer())

        self.assertEqual(result["source"], "local")
        self.assertEqual(result["intent"], "self_harm")
        post.assert_not_called()

    def test_slow_gemini_is_not_waited_for_and_then_left_alone(self):
        def slow(*args, **kwargs):
            time.sleep(1)
            return answer()

        with patch.object(settings, "GEMINI_MOOD_TIMEOUT", 0.1):
            started = time.time()
            result, _ = self.analyse("I am very happy today", side_effect=slow)
            waited = time.time() - started
            again, post = self.analyse("I am very happy today", answer())

        self.assertEqual(result["source"], "local")
        self.assertLess(waited, 0.9)
        self.assertEqual(again["source"], "local")
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
