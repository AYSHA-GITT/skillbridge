"""
Gemini quota protection (2026-12-25): the circuit breaker, one generation at a time per
skill, reuse of stored quiz questions, and basic roadmaps that are never stored as if the
AI had generated them. No test calls a real service.
"""
from tests.base import app, db, reset_db, make_student, login, IS_POSTGRES  # must be first

import threading
import time
import unittest
from datetime import timedelta
from unittest import mock

import httpx

from models import (ContentGenerationState, QuestionBank, QuizQuestionHistory, RoadmapTemplate, Skill,
                    SkillGap, SkillVerification, StudyPlan)
from routes import student as student_routes
from utils import gemini_client as GC
from utils import generation_state as GS
from utils import question_bank_manager as qbm
from utils import roadmap_generator as RG


class ApiError(Exception):
    def __init__(self, code, text=""):
        super().__init__(f"{code} {text}")
        self.code = code


def question(n, difficulty="Medium", topic="gadget"):
    # wording differs enough not to be treated as a repeat
    word = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet",
            "kilo", "lima", "mike", "november", "oscar", "papa", "quebec", "romeo", "sierra", "tango"][n % 20]
    return {"question": f"How does {topic} {word} handle {word}{n} input?", "option_a": "right", "option_b": "wrong b",
            "option_c": "wrong c", "option_d": "wrong d", "correct_answer": "A", "difficulty": difficulty}


def ai_days(n=4, word="Real"):
    return [{"day_number": i, "topic": f"{word} topic {i}", "description": f"Study {i}",
             "resource_hint": f"YouTube: {word} {i}", "duration_hours": 1.5} for i in range(1, n + 1)]


class Base(unittest.TestCase):
    def setUp(self):
        reset_db()
        GC.reset_breaker()
        self.addCleanup(GC.reset_breaker)
        self.ctx = app.app_context()
        self.ctx.push()
        self.sid = make_student("quota@x.edu", target_career="Data Scientist")
        self.c = app.test_client()
        login(self.c, "quota@x.edu")

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def skill(self, name, evidence="applied"):
        s = Skill(student_id=self.sid, skill_name=name, source="resume", evidence_strength=evidence)
        db.session.add(s)
        db.session.commit()
        return s.id

    def cooldown_over(self, key):
        db.session.get(ContentGenerationState, key).next_attempt_at = GS._now() - timedelta(seconds=1)
        db.session.commit()


class BreakerTests(Base):
    def calls(self, error=None, times=1, model="m1"):
        fn = mock.Mock(side_effect=error, return_value="ok")
        wrapped = GC.guarded(fn)
        for _ in range(times):
            try:
                wrapped(model=model, contents="x")
            except Exception as e:
                self.last = e
        return fn.call_count

    def test_exhausted_daily_quota_stops_calls_to_that_model_only(self):
        err = ApiError(429, "RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel 'retryDelay': '46837s'")
        self.assertEqual(self.calls(err, times=5), 1)
        self.assertIsInstance(self.last, GC.GeminiUnavailable)
        self.assertLessEqual(self.last.retry_after, GC.MAX_BLOCK_SECONDS)    # re-checked within the hour
        self.assertEqual(self.calls(model="m2"), 1)
        self.assertEqual(GC.retry_after(["m1", "m2"]), 0)
        self.assertGreater(GC.retry_after(["m1"]), 3500)

    def test_short_rate_limit_uses_the_delay_google_sent(self):
        self.calls(ApiError(429, "RESOURCE_EXHAUSTED PerMinute 'retryDelay': '12s'"))
        self.assertTrue(10 < GC.retry_after(["m1"]) <= 12)

    def test_block_ends_by_itself(self):
        self.calls(ApiError(429, "retryDelay: '5s'"))
        later = time.monotonic() + 6
        with mock.patch.object(GC.time, "monotonic", lambda: later):
            self.assertEqual(self.calls(), 1)

    def test_rejected_key_stops_every_model(self):
        self.calls(ApiError(400, "API key not valid. Please pass a valid API key."))
        self.assertEqual(self.calls(model="m2"), 0)

    def test_an_ordinary_bad_request_does_not_open_the_breaker(self):
        self.assertEqual(self.calls(ApiError(400, "prompt too long"), times=3), 3)

    def test_two_timeouts_in_a_row_open_it_but_one_does_not(self):
        self.assertEqual(self.calls(httpx.ReadTimeout("slow")), 1)
        self.assertEqual(self.calls(), 1)                                      # success resets the count
        self.assertEqual(self.calls(httpx.ReadTimeout("slow"), times=4), 2)
        self.assertEqual(self.calls(model="m2"), 0)

    def test_every_client_is_guarded(self):
        client = GC.make_client("test-key")
        GC._block("*", 30, "test")
        with self.assertRaises(GC.GeminiUnavailable):
            client.models.generate_content(model="gemini-3.5-flash", contents="x")


class GenerationStateTests(Base):
    def test_only_one_holder_and_no_retry_while_cooling_down(self):
        owner = GS.begin("k")
        self.assertTrue(owner)
        self.assertIsNone(GS.begin("k"))
        self.assertTrue(GS.in_progress("k"))
        GS.fail("k", owner, "x", retry_after=10)
        self.assertIsNone(GS.begin("k"))
        self.assertTrue(290 < GS.seconds_until_retry("k") <= 301)
        self.cooldown_over("k")
        owner = GS.begin("k")
        GS.fail("k", owner, "x")
        self.assertGreater(GS.seconds_until_retry("k"), 590)                   # back-off grows
        self.cooldown_over("k")
        GS.succeed("k", GS.begin("k"))
        self.assertEqual(db.session.get(ContentGenerationState, "k").failure_count, 0)

    def test_a_crashed_holder_does_not_block_forever(self):
        old = GS.begin("k", lease_seconds=-1)
        new = GS.begin("k")
        self.assertTrue(new)
        self.assertFalse(GS.succeed("k", old))                                 # too late: lease was taken over
        self.assertTrue(GS.owns("k", new))


class QuizReuseTests(Base):
    def quiz(self, sid):
        return self.c.get(f"/api/student/get_quiz/{sid}")

    def submit(self, sid, qs):
        return self.c.post(f"/api/student/submit_quiz/{sid}", json={"answers": {str(q["id"]): "A" for q in qs}})

    def test_opening_a_curated_quiz_never_calls_the_ai(self):
        sid = self.skill("docker")
        with mock.patch.object(qbm, "generate_questions") as gen:
            for _ in range(5):
                self.assertEqual(len(self.quiz(sid).get_json()["questions"]), 5)
        gen.assert_not_called()

    def test_new_skill_is_generated_once_then_reused(self):
        sid = self.skill("haskell")
        batch = [question(i, d) for i, d in enumerate(["Easy", "Medium", "Hard"] * 3 + ["Easy"])]
        with mock.patch.object(qbm, "generate_questions", return_value=batch) as gen:
            for _ in range(4):
                self.assertEqual(self.quiz(sid).status_code, 200)
        self.assertEqual(gen.call_count, 1)

    def test_retake_gets_new_questions_and_generates_only_when_needed(self):
        sid = self.skill("docker")                      # 6 curated questions, quiz of 5
        first = self.quiz(sid).get_json()["questions"]
        self.assertEqual(self.submit(sid, first).status_code, 201)
        self.assertEqual(QuizQuestionHistory.query.count(), 5)
        batch = [question(i, d) for i, d in enumerate(["Easy", "Medium", "Hard"] * 3 + ["Easy"])]
        with mock.patch.object(qbm, "generate_questions", return_value=batch) as gen:
            second = self.quiz(sid).get_json()["questions"]
            self.quiz(sid)
        self.assertEqual(gen.call_count, 1)
        self.assertFalse({q["id"] for q in first} & {q["id"] for q in second})
        self.assertEqual({q["difficulty"] for q in second}, {"Easy", "Medium", "Hard"})

    def test_retake_still_works_when_the_ai_is_down(self):
        sid = self.skill("docker")
        first = self.quiz(sid).get_json()["questions"]
        self.submit(sid, first)
        with mock.patch.object(qbm, "generate_questions", return_value=None) as gen:
            for _ in range(3):
                res = self.quiz(sid)
                self.assertEqual((res.status_code, len(res.get_json()["questions"])), (200, 5))
        self.assertEqual(gen.call_count, 1)             # cooling down after the first failure

    def test_failure_is_not_repeated_on_every_click_and_recovers(self):
        sid = self.skill("haskell")
        with mock.patch.object(qbm, "generate_questions", return_value=None) as gen:
            for _ in range(5):
                res = self.quiz(sid)
                self.assertEqual(res.status_code, 503)
        self.assertEqual(gen.call_count, 1)
        self.assertGreater(res.get_json()["retry_after_seconds"], 0)
        self.cooldown_over("quiz:haskell")
        with mock.patch.object(qbm, "generate_questions", return_value=[question(i) for i in range(8)]):
            self.assertEqual(self.quiz(sid).status_code, 200)

    def test_repeats_are_neither_stored_nor_asked_nor_accepted(self):
        sid = self.skill("zig")
        for i in range(5):
            for _ in range(3):                           # the same text stored three times
                db.session.add(QuestionBank(skill_name="zig", **question(i)))
        db.session.commit()
        qs = self.quiz(sid).get_json()["questions"]
        self.assertEqual(len({q["question"] for q in qs}), 5)
        same = QuestionBank.query.filter_by(skill_name="zig", question=question(0)["question"]).all()
        others = QuestionBank.query.filter_by(skill_name="zig", question=question(1)["question"]).all()
        res = self.submit(sid, [{"id": q.id} for q in same + others[:2]])
        self.assertEqual(res.status_code, 400)           # five answers, but only two questions
        self.assertEqual(SkillVerification.query.count(), 0)
        before = QuestionBank.query.count()
        reworded = dict(question(0), question=question(0)["question"].upper() + "!!")
        self.assertEqual(qbm._store_generated("zig", [reworded], 10), 0)
        self.assertEqual(QuestionBank.query.count(), before)

    def test_malformed_ai_items_are_rejected_not_fatal(self):
        bad = [None, "x", dict(question(1), option_b=5), dict(question(2), question="q" * 501), {}]
        with mock.patch.object(qbm, "generate_questions", return_value=bad + [question(3)]):
            self.assertEqual(qbm.ensure_minimum_questions("nim"), 1)

    def test_answers_leave_with_the_account(self):
        sid = self.skill("docker")
        self.submit(sid, self.quiz(sid).get_json()["questions"])
        res = self.c.delete("/api/student/account/delete", json={"confirmation": "DELETE_MY_ACCOUNT"})
        self.assertEqual(res.status_code, 200, res.get_json())
        self.assertEqual(QuizQuestionHistory.query.count(), 0)


class ConcurrencyTests(Base):
    def run_together(self, fn, n=6):
        results, errors, gate = [], [], threading.Barrier(n)

        def work():
            with app.app_context():
                try:
                    gate.wait(10)
                    results.append(fn())
                except Exception as e:
                    errors.append(repr(e))
                finally:
                    db.session.remove()
        threads = [threading.Thread(target=work) for _ in range(n)]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        self.assertEqual(errors, [])
        return results

    def test_simultaneous_quiz_requests_generate_once(self):
        calls = []

        def slow(*a, **k):
            calls.append(1)
            time.sleep(0.8)
            return [question(i) for i in range(10)]
        with mock.patch.object(qbm, "generate_questions", slow):
            counts = self.run_together(lambda: qbm.ensure_minimum_questions("haskell"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(counts, [10] * 6)               # the others waited for the result
        self.assertEqual(QuestionBank.query.filter_by(skill_name="haskell").count(), 10)

    def test_simultaneous_roadmap_requests_generate_once(self):
        calls = []

        def slow(*a, **k):
            calls.append(1)
            time.sleep(0.8)
            return ai_days()
        with mock.patch.object(RG, "generate_roadmap_days", slow):
            sources = self.run_together(lambda: RG.ensure_roadmap_template("haskell", "Medium").source)
        self.assertEqual(len(calls), 1)
        self.assertEqual(sorted(sources), ["ai_cached"] * 5 + ["ai_generated"])
        self.assertEqual(RoadmapTemplate.query.count(), 4)

    def same_request_together(self, path, body=None):
        """One student's request arriving 6 times at once. Writing is slowed down, so without
        a lock every request passes the 'already there?' check before the first one saves."""
        def post():
            c = app.test_client()
            login(c, "quota@x.edu")
            self.gate.wait(20)
            return c.post(path, json=body or {}).status_code
        self.gate = threading.Barrier(6)
        apply_plan = student_routes._apply_plan

        def slow(*a, **k):
            time.sleep(0.15)
            return apply_plan(*a, **k)
        with mock.patch.object(student_routes, "_apply_plan", slow), \
                mock.patch.object(RG, "generate_roadmap_days", side_effect=lambda s, n: ai_days(n)):
            statuses = self.run_together(post)
        db.session.rollback()
        gaps = [g.missing_skill for g in SkillGap.query.filter_by(student_id=self.sid)]
        days = [(d.skill_name, d.day_number) for d in StudyPlan.query.filter_by(student_id=self.sid)]
        self.assertEqual(len(gaps), len(set(gaps)), gaps)
        self.assertEqual(len(days), len(set(days)), days)
        return sorted(statuses), gaps, days

    def test_adding_the_same_skill_together_stores_one_plan(self):
        statuses, gaps, days = self.same_request_together(
            "/api/student/roadmap/skills", {"skill_name": "haskell", "importance": "preferred"})
        self.assertEqual((statuses, gaps, len(days)), ([200] * 5 + [201], ["haskell"], 4))

    def test_generating_the_roadmap_together_stores_one_plan(self):
        statuses, gaps, days = self.same_request_together("/api/student/generate_roadmap")
        self.assertEqual((statuses, len(gaps), len(days)), ([200] * 6, 3, 21))

    def test_analysing_the_gaps_together_stores_them_once(self):
        statuses, gaps, _ = self.same_request_together("/api/student/analyze_skill_gap")
        self.assertEqual(statuses, [200] * 6)
        self.assertGreater(len(gaps), 3)

    def test_day_completed_while_its_plan_is_replaced(self):
        db.session.add(SkillGap(student_id=self.sid, missing_skill="haskell", importance="Medium", category="Required"))
        for day in RG.get_fallback_roadmap("haskell", 4):
            db.session.add(StudyPlan(student_id=self.sid, skill_name="haskell", day_number=day["day_number"],
                                     topic=day["topic"], is_completed=False))
        db.session.commit()
        first = StudyPlan.query.filter_by(day_number=1).one().id
        replacing, apply_plan, status = threading.Event(), student_routes._apply_plan, []

        def slow(*a, **k):
            replacing.set()
            time.sleep(0.6)
            return apply_plan(*a, **k)

        def complete():
            c = app.test_client()
            login(c, "quota@x.edu")
            replacing.wait(20)
            status.append(c.post(f"/api/student/complete_roadmap_day/{first}").status_code)
        t = threading.Thread(target=complete)
        t.start()
        with mock.patch.object(student_routes, "_apply_plan", slow), \
                mock.patch.object(RG, "generate_roadmap_days", side_effect=lambda s, n: ai_days(n)):
            self.assertTrue(self.c.post("/api/student/roadmap/skills/upgrade",
                                        json={"skill_name": "haskell"}).get_json()["upgraded"])
        t.join(60)
        db.session.rollback()
        # never "Marked complete" for a day that was then deleted: the student is told it changed
        self.assertEqual((status, StudyPlan.query.filter_by(is_completed=True).count()), ([404], 0))
        self.assertEqual(StudyPlan.query.count(), 4)


class RoadmapSourceTests(Base):
    def add(self, name):
        return self.c.post("/api/student/roadmap/skills", json={"skill_name": name, "importance": "preferred"}).get_json()

    def upgrade(self, name):
        return self.c.post("/api/student/roadmap/skills/upgrade", json={"skill_name": name})

    def test_basic_plan_is_labelled_and_not_stored_as_generated(self):
        with mock.patch.object(RG, "get_genai_client", lambda: None):
            body = self.add("rest api")
        self.assertEqual(body["roadmap_group"]["plan_source"], "fallback")
        self.assertEqual(len(body["roadmap_group"]["days"]), 4)
        self.assertEqual(RoadmapTemplate.query.count(), 0)

    def test_no_repeated_calls_while_unavailable_then_recovers(self):
        with mock.patch.object(RG, "generate_roadmap_days", side_effect=RG.get_fallback_roadmap) as gen:
            for _ in range(4):
                self.assertEqual(RG.ensure_roadmap_template("rest api", "Medium").source, "fallback")
        self.assertEqual(gen.call_count, 1)
        self.cooldown_over("roadmap:rest api")
        with mock.patch.object(RG, "generate_roadmap_days", return_value=ai_days()) as gen:
            self.assertEqual(RG.ensure_roadmap_template("rest api", "Medium").source, "ai_generated")
            self.assertEqual(RG.ensure_roadmap_template("REST APIs", "Medium").source, "ai_cached")
        self.assertEqual(gen.call_count, 1)

    def test_template_stored_by_an_older_version_is_recognised_and_replaced(self):
        for day in RG.get_fallback_roadmap("cloud computing", 4):
            db.session.add(RoadmapTemplate(skill_name="cloud computing", **day))
        db.session.commit()
        out = app.test_cli_runner().invoke(args=["roadmaps", "audit"]).output
        self.assertIn("cloud computing", out)
        with mock.patch.object(RG, "generate_roadmap_days", return_value=ai_days(4, "Cloud")) as gen:
            self.assertIn("dry-run", app.test_cli_runner().invoke(args=["roadmaps", "regenerate"]).output)
            gen.assert_not_called()
            self.assertIn("ai_generated", app.test_cli_runner().invoke(args=["roadmaps", "regenerate", "--apply"]).output)
        db.session.expire_all()
        self.assertEqual([r.topic for r in RoadmapTemplate.query.order_by(RoadmapTemplate.day_number)],
                         [f"Cloud topic {i}" for i in range(1, 5)])

    def test_upgrade_keeps_completed_days(self):
        with mock.patch.object(RG, "generate_roadmap_days", side_effect=RG.get_fallback_roadmap):
            day1 = self.add("rest api")["roadmap_group"]["days"][0]
            self.c.post(f"/api/student/complete_roadmap_day/{day1['id']}")
            res = self.upgrade("rest api").get_json()
        self.assertFalse(res["upgraded"])
        self.assertGreater(res["retry_after_seconds"], 0)
        self.cooldown_over("roadmap:rest api")
        with mock.patch.object(RG, "generate_roadmap_days", return_value=ai_days()):
            res = self.upgrade("rest api").get_json()
        self.assertTrue(res["upgraded"], res)
        days = res["roadmap_group"]["days"]
        self.assertEqual((days[0]["id"], days[0]["topic"], days[0]["is_completed"]), (day1["id"], day1["topic"], True))
        self.assertEqual([d["topic"] for d in days[1:]], ["Real topic 2", "Real topic 3", "Real topic 4"])
        self.assertEqual(res["roadmap_group"]["plan_source"], "ai_generated")
        self.assertEqual(self.c.get("/api/student/get_roadmap").get_json()["roadmap"][0]["plan_source"], "ai_cached")
        self.assertEqual(self.upgrade("cobol").status_code, 404)

    def test_regenerating_keeps_progress(self):
        db.session.add_all([SkillGap(student_id=self.sid, missing_skill="kafka", importance="High", category="Required"),
                            StudyPlan(student_id=self.sid, skill_name="old skill", day_number=1, topic="Old", is_completed=True),
                            StudyPlan(student_id=self.sid, skill_name="old skill", day_number=2, topic="Old 2", is_completed=False)])
        db.session.commit()
        with mock.patch.object(RG, "generate_roadmap_days", side_effect=lambda s, n: ai_days(n)):
            first = self.c.post("/api/student/generate_roadmap").get_json()["roadmap"]
            kafka = next(g for g in first if g["skill"] == "kafka")
            self.c.post(f"/api/student/complete_roadmap_day/{kafka['days'][2]['id']}")
            second = self.c.post("/api/student/generate_roadmap").get_json()["roadmap"]
        again = next(g for g in second if g["skill"] == "kafka")
        self.assertEqual([d["id"] for d in again["days"]], [d["id"] for d in kafka["days"]])
        self.assertTrue(again["days"][2]["is_completed"])
        self.assertEqual([d["topic"] for d in next(g for g in second if g["skill"] == "old skill")["days"]], ["Old"])

    def test_unusable_ai_plan_counts_as_a_failure(self):
        for bad in ([{"topic": ""}] * 4, ai_days(2), {"day": 1}, ["x"], []):
            self.assertIsNone(RG._clean_days(bad, 4))
        long = [dict(d, topic="t" * 900, resource_hint="h" * 900, duration_hours="x") for d in ai_days()]
        self.assertTrue(all(len(d["topic"]) == 200 and len(d["resource_hint"]) == 300 and d["duration_hours"] == 1.5
                            for d in RG._clean_days(long, 4)))


if __name__ == "__main__":
    unittest.main()
