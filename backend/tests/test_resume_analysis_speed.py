"""
Resume analysis must not keep a student waiting longer than necessary:
* the Gemini step has one overall time limit, and Google's own 504 counts as a timeout;
* the page is told when the text is the built-in summary instead of an AI answer;
* a MiniLM model that is already on disk loads without contacting Hugging Face.
"""
from tests.base import app, db, reset_db, make_student, login  # must be first

import http.server
import json
import os
import threading
import unittest
from unittest import mock

import httpx
import numpy as np

from models import Resume, Skill
from rag import embedding_engine as EE
from rag.rag_pipeline import RAGPipeline
from utils import gemini_client as GC

AI_TEXT = "An AI answer that is comfortably longer than thirty characters."


class GoogleError(Exception):
    def __init__(self, code, status):
        super().__init__(f"{code} {status}. {{'error': {{'code': {code}, 'status': '{status}'}}}}")
        self.code = code


class FakeGemini:
    """Each model name maps to (seconds it takes, exception or text). A fake clock is moved on."""
    def __init__(self, clock, **behaviour):
        self.clock, self.behaviour, self.calls = clock, behaviour, []
        self.models = self

    def generate_content(self, model, contents, config=None):
        self.calls.append((model, config))
        seconds, result = self.behaviour[model]
        self.clock[0] += seconds
        if isinstance(result, Exception):
            raise result
        return mock.Mock(text=result)


def models_called(client):
    return [m for m, _ in client.calls]


class GeminiTimeLimitTests(unittest.TestCase):
    MODELS = ("a", "b", "c")

    def run_with(self, **behaviour):
        clock = [1000.0]
        client = FakeGemini(clock, **behaviour)
        with mock.patch.object(GC, "_now", lambda: clock[0]):
            answer = GC.generate_text_within(client, self.MODELS, "prompt")
        if answer:
            self.assertEqual(answer[1], models_called(client)[-1])   # the model that really answered
        return answer and answer[0], client, clock[0] - 1000.0

    def test_google_504_is_recognised_as_a_timeout(self):
        self.assertTrue(GC.is_server_timeout(GoogleError(504, "DEADLINE_EXCEEDED")))
        self.assertTrue(GC.is_server_timeout(GoogleError(499, "DEADLINE_EXCEEDED")))
        for other in (GoogleError(503, "UNAVAILABLE"), GoogleError(429, "RESOURCE_EXHAUSTED"), ValueError("x")):
            self.assertFalse(GC.is_server_timeout(other))

    def test_first_answer_is_returned(self):
        text, client, _ = self.run_with(a=(3, AI_TEXT))
        self.assertEqual((text, models_called(client)), (AI_TEXT, ["a"]))

    def test_slow_first_model_leaves_time_for_a_second(self):
        text, client, _ = self.run_with(a=(GC.ATTEMPT_SECONDS, GoogleError(504, "DEADLINE_EXCEEDED")), b=(6, AI_TEXT))
        self.assertEqual((text, models_called(client)), (AI_TEXT, ["a", "b"]))

    def test_repeated_504s_stay_within_the_total_limit(self):
        slow = GoogleError(504, "DEADLINE_EXCEEDED")
        text, client, took = self.run_with(a=(GC.ATTEMPT_SECONDS, slow), b=(10, slow), c=(1, AI_TEXT))
        self.assertIsNone(text)
        self.assertEqual(models_called(client), ["a", "b"])       # no third attempt
        self.assertLessEqual(took, GC.ANALYSIS_BUDGET_SECONDS)

    def test_no_attempt_is_given_more_time_than_is_left(self):
        slow = GoogleError(504, "DEADLINE_EXCEEDED")
        _, client, _ = self.run_with(a=(GC.ATTEMPT_SECONDS, slow), b=(10, slow))
        first, second = (c.http_options for _, c in client.calls)
        self.assertLessEqual(first.timeout, (GC.ATTEMPT_SECONDS + 1) * 1000)
        self.assertLessEqual(second.timeout, (GC.ANALYSIS_BUDGET_SECONDS - GC.ATTEMPT_SECONDS) * 1000)
        for options in (first, second):                           # Google gives up before we do
            self.assertLess(int(options.headers["X-Server-Timeout"]) * 1000, options.timeout)
            self.assertGreaterEqual(int(options.headers["X-Server-Timeout"]), GC.MIN_SERVER_DEADLINE_SECONDS)

    def test_no_reply_at_all_stops_immediately(self):
        text, client, _ = self.run_with(a=(15, httpx.ReadTimeout("slow")), b=(1, AI_TEXT))
        self.assertEqual((text, models_called(client)), (None, ["a"]))

    def test_quick_failures_still_try_the_other_models(self):
        text, client, _ = self.run_with(a=(0.2, GoogleError(429, "RESOURCE_EXHAUSTED")),
                                        b=(0.2, GoogleError(404, "NOT_FOUND")), c=(4, AI_TEXT))
        self.assertEqual((text, models_called(client)), (AI_TEXT, ["a", "b", "c"]))

    def test_real_client_sends_the_limits(self):
        """Through the real google-genai library, against a local server that answers 504 then 200."""
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                seen.append(self.headers.get("X-Server-Timeout"))
                code, body = (504, {"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline expired"}}) \
                    if len(seen) == 1 else (200, {"modelVersion": "b-real-version", "candidates": [{"content": {"role": "model", "parts": [{"text": AI_TEXT}]}}]})
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        GC.reset_breaker()
        self.addCleanup(GC.reset_breaker)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with mock.patch.dict(os.environ, {"GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{server.server_port}"}):
            answer = GC.generate_text_within(GC.make_client("test-key"), self.MODELS, "prompt")
        self.assertEqual(answer, (AI_TEXT, "b-real-version"))        # as reported by the response
        self.assertEqual(seen, [str(GC.ATTEMPT_SECONDS)] * 2)


class ResumeAnalysisEndpointTests(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.sid = make_student("speed@test.com", target_career="data analyst")
        with app.app_context():
            r = Resume(student_id=self.sid, file_path="r.pdf", original_filename="r.pdf",
                       parsed_text="SKILLS\nPython, SQL, Excel\nPROJECTS\nBuilt dashboards with Python and SQL.")
            db.session.add(r)
            db.session.commit()
            self.rid = r.id
        self.client = app.test_client()
        login(self.client, "speed@test.com")

    def analyse(self, gemini):
        engine = mock.patch.object(EE.EmbeddingEngine, "_load_model", lambda s: setattr(s, "_use_fallback", True))
        with engine, mock.patch.object(RAGPipeline, "_get_gemini_client", lambda s: gemini):
            res = self.client.post(f"/api/student/rag/analyze_resume/{self.rid}", json={})
        self.assertEqual(res.status_code, 200, res.get_json())
        return res.get_json()["rag_analysis"]

    def test_ai_answer_names_the_model_that_wrote_it(self):
        slow = (GC.ATTEMPT_SECONDS, GoogleError(504, "DEADLINE_EXCEEDED"))
        for model, behaviour in (("gemini-3.5-flash", {"gemini-3.5-flash": (1, AI_TEXT)}),
                                 ("gemini-3.5-flash-lite", {"gemini-3.5-flash": slow, "gemini-3.5-flash-lite": (1, AI_TEXT)})):
            body = self.analyse(FakeGemini([0.0], **behaviour))
            self.assertEqual((body["explanation"], body["explanation_source"], body["explanation_model"]),
                             (AI_TEXT, "ai", model))

    def test_built_in_text_is_labelled_and_skills_are_kept(self):
        saved = self.client.post(f"/api/student/extract_skills/{self.rid}").get_json()["skills"]
        for gemini in (None, FakeGemini([0.0], **{m: (0, GoogleError(429, "RESOURCE_EXHAUSTED")) for m in
                                                  ("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash")})):
            body = self.analyse(gemini)
            self.assertEqual(body["explanation_source"], "built_in")
            self.assertIsNone(body["explanation_model"])
            self.assertIn("Action Plan", body["explanation"])
            self.assertEqual({s["skill_name"] for s in body["explicit_skills"]}, {s["skill_name"] for s in saved})
        with app.app_context():
            self.assertEqual(Skill.query.filter_by(student_id=self.sid).count(), len(saved))


class LocalModelTests(unittest.TestCase):
    def load(self, constructor):
        fake = mock.Mock(SentenceTransformer=mock.Mock(side_effect=constructor))
        engine = EE.EmbeddingEngine()
        with mock.patch.dict("sys.modules", {"sentence_transformers": fake}):
            engine._load_model()
            engine._load_model()                                  # loaded once, then reused
        return engine, [c.kwargs for c in fake.SentenceTransformer.call_args_list]

    @staticmethod
    def model():
        m = mock.Mock()
        m.get_embedding_dimension.return_value = 384
        m.encode.side_effect = lambda texts, **k: np.ones((len(texts), 384))
        return m

    def test_model_on_disk_is_loaded_without_going_online(self):
        engine, calls = self.load(lambda name, **k: self.model())
        self.assertEqual(calls, [{"local_files_only": True}])
        self.assertTrue(engine.is_semantic)

    def test_missing_or_damaged_model_is_fetched_online(self):
        def constructor(name, local_files_only=False):
            if local_files_only:
                raise OSError("not on disk")
            return self.model()
        engine, calls = self.load(constructor)
        self.assertEqual(calls, [{"local_files_only": True}, {}])
        self.assertTrue(engine.is_semantic)

    def test_keyword_fallback_when_neither_works(self):
        def constructor(name, **k):
            raise OSError("no model, no network")
        engine, calls = self.load(constructor)
        self.assertEqual(len(calls), 2)
        self.assertFalse(engine.is_semantic)


if __name__ == "__main__":
    unittest.main()
