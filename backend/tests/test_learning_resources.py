"""
YouTube / GitHub recommendations (2026-12-25): relevance rules, persistent cache, quota
protection, request deduplication and the roadmap video endpoint. HTTP is always mocked.
"""
from tests.base import app, db, reset_db, make_student, login  # must be first

import os
import threading
import time
import unittest
from datetime import timedelta
from unittest import mock

import requests

from models import ApiUsage, ContentGenerationState, LearningResourceCache, StudyPlan
from utils import github_api as GH
from utils import learning_resources as LR
from utils import rate_limit
from utils import youtube_api as YT


class Reply:
    def __init__(self, body=None, status=200, headers=None):
        self.body, self.status_code, self.headers = body if body is not None else {}, status, headers or {}

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def video(vid, title, views=50000, duration="PT12M5S", description="", privacy="public", lang="en", channel="Teacher"):
    return {"id": vid.ljust(11, "x"), "snippet": {"title": title, "description": description, "channelTitle": channel,
                                                "defaultAudioLanguage": lang, "liveBroadcastContent": "none"},
            "contentDetails": {"duration": duration}, "status": {"privacyStatus": privacy, "uploadStatus": "processed"},
            "statistics": {"viewCount": str(views)}}


def repo(name, description, stars=500, language="Python", topics=(), **extra):
    return dict({"name": name.split("/")[1], "full_name": name, "description": description, "stargazers_count": stars,
                 "language": language, "topics": list(topics), "license": {}, "pushed_at": "2026-10-01T00:00:00Z",
                 "fork": False, "archived": False}, **extra)


class Base(unittest.TestCase):
    def setUp(self):
        reset_db()
        LR.reset_pauses()
        GH._token_rejected = False
        env = mock.patch.dict(os.environ, {"LEARNING_RESOURCES_ENABLED": "1", "YOUTUBE_API_KEY": "yt-secret",
                                           "GITHUB_TOKEN": "gh-secret"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(LR.reset_pauses)
        self.addCleanup(setattr, GH, "_token_rejected", False)
        self.ctx = app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def http(self, handler):
        self.calls = []

        def get(url, params=None, headers=None, timeout=None):
            self.calls.append((url, dict(params or {}), dict(headers or {}), timeout))
            out = handler(url, params or {}, headers or {})
            if isinstance(out, Exception):
                raise out
            return out
        p = mock.patch.object(requests, "get", get)
        p.start()
        self.addCleanup(p.stop)

    def youtube(self, *videos):
        self.http(lambda url, params, h: Reply({"items": [{"id": {"videoId": v["id"]}} for v in videos]})
                  if url.endswith("/search") else Reply({"items": list(videos)}))

    def searches(self):
        return [c for c in self.calls if "/search" in c[0]]


class QueryTests(Base):
    def test_ambiguous_names_are_searched_with_context(self):
        self.assertIn("R programming for data science", YT.build_query("r"))
        self.assertIn("Golang", YT.build_query("go"))
        self.assertIn("statistics for data science", YT.build_query("statistics"))
        q = YT.build_query("r", "Data Manipulation", "YouTube: dplyr tutorial for beginners R")
        self.assertIn("dplyr", q)
        self.assertEqual(q.lower().count("beginners"), 1)

    def test_mentions(self):
        for text, skill, expected in [("Learn R programming", "r", True), ("Letter R phonics", "r", False),
                                      ("Bangla news R", "r", False), ("C++ tutorial", "c", False),
                                      ("C programming course", "c", True), ("Let's go outside", "go", False),
                                      ("Golang in one hour", "go", True), ("JavaScript course", "java", False),
                                      ("Seaborn plots", "seaborn", True), ("REST APIs explained", "rest api", True)]:
            self.assertEqual(LR.mentions_skill(text, skill), expected, (text, skill))

    def test_soft_skills(self):
        for name in ("communication", "Leadership skills", "problem solving", "public speaking"):
            self.assertTrue(LR.is_soft_skill(name), name)
        for name in ("python", "rest api", "agile"):
            self.assertFalse(LR.is_soft_skill(name), name)


class YouTubeTests(Base):
    def test_only_relevant_playable_videos_in_ranked_order(self):
        good = video("good", "Statistics for data science: mean, median and mode explained")
        self.youtube(video("exam", "SSC CGL Statistics tutorial"), video("news", "R news today tutorial"),
                     video("short", "Statistics tutorial", duration="PT45S"),
                     video("private", "Statistics tutorial mean median", privacy="private"),
                     video("other", "Guitar tutorial for beginners", views=9_000_000),
                     video("weak", "Statistics course", views=900), good, dict(good, id="copyxxxxxxx"))
        res = YT.recommend_videos("statistics", "Mean, Median and Mode")
        self.assertEqual([v["video_id"] for v in res["videos"]], ["goodxxxxxxx", "weakxxxxxxx"])
        first = res["videos"][0]
        self.assertEqual((first["channel"], first["duration"]), ("Teacher", "12:05"))
        self.assertEqual(first["url"], "https://www.youtube.com/watch?v=goodxxxxxxx")
        self.assertTrue(first["thumbnail"].startswith("https://i.ytimg.com/vi/goodxxxxxxx/"))

    def test_result_is_cached_for_everyone_and_expires(self):
        self.youtube(video("a", "Docker tutorial for beginners"))
        self.assertFalse(YT.recommend_videos("docker", "Images")["cached"])
        self.assertTrue(YT.recommend_videos("Docker", "Images")["cached"])
        self.assertEqual(len(self.searches()), 1)
        row = LearningResourceCache.query.one()
        self.assertLessEqual((row.expires_at - row.fetched_at).days, 30)      # YouTube API terms
        row.expires_at = row.fetched_at - timedelta(days=1)
        db.session.commit()
        self.assertFalse(YT.recommend_videos("docker", "Images")["cached"])
        self.assertEqual(LearningResourceCache.query.count(), 1)

    def test_no_match_is_remembered_too(self):
        self.youtube(video("a", "Funny cats"))
        self.assertEqual(YT.recommend_videos("docker")["status"], "empty")
        YT.recommend_videos("docker")
        self.assertEqual(len(self.calls), 2)

    def test_quota_refusal_stops_calls_and_recovers(self):
        self.http(lambda *a: Reply({"error": {"errors": [{"reason": "quotaExceeded"}]}}, 403))
        res = YT.recommend_videos("docker")
        self.assertEqual((res["status"], res["videos"]), ("unavailable", []))
        self.assertIn("results?search_query=docker", res["search_url"])
        for skill in ("docker", "python", "react"):
            YT.recommend_videos(skill)
        self.assertEqual(len(self.calls), 1)
        LR.reset_pauses()
        ContentGenerationState.query.update({"next_attempt_at": None})
        db.session.commit()
        self.youtube(video("a", "Docker tutorial"))
        self.assertEqual(YT.recommend_videos("docker")["status"], "ok")

    def test_bad_key_timeout_server_error_and_garbage_never_raise(self):
        for reply in (Reply({"error": {"errors": [{"reason": "badRequest"}]}}, 400), requests.Timeout("slow"),
                      requests.ConnectionError("down"), Reply({}, 500), Reply(ValueError("not json")), Reply({"items": None})):
            db.session.remove()      # PostgreSQL cannot drop tables under an open transaction
            reset_db()
            LR.reset_pauses()
            self.http(lambda *a, r=reply: r)
            res = YT.recommend_videos("docker")
            self.assertEqual(res["videos"], [], reply)
            self.assertTrue(res["search_url"])

    def test_key_is_not_in_the_url_and_requests_have_a_timeout(self):
        self.youtube(video("a", "Docker tutorial"))
        YT.recommend_videos("docker")
        for url, params, headers, timeout in self.calls:
            self.assertNotIn("yt-secret", url + str(params))
            self.assertEqual(headers["X-Goog-Api-Key"], "yt-secret")
            self.assertTrue(timeout)

    def test_daily_budget(self):
        self.youtube(video("a", "Python and Docker and React tutorial"))
        with mock.patch.dict(os.environ, {"YOUTUBE_DAILY_SEARCHES": "2"}):
            for skill in ("docker", "python", "react"):
                last = YT.recommend_videos(skill)
        self.assertEqual((len(self.searches()), last["status"]), (2, "unavailable"))
        self.assertEqual(ApiUsage.query.one().calls, 2)

    def test_without_a_key_or_when_disabled_nothing_is_called(self):
        self.youtube(video("a", "Docker tutorial"))
        with mock.patch.dict(os.environ, {"YOUTUBE_API_KEY": ""}):
            self.assertTrue(YT.search_youtube_videos("docker")[0]["is_search_link"])
        with mock.patch.dict(os.environ, {"LEARNING_RESOURCES_ENABLED": "0"}):
            YT.recommend_videos("docker")
        self.assertEqual(self.calls, [])

    def test_simultaneous_lookups_make_one_request(self):
        v = video("a", "Docker tutorial")

        def slow(url, *a):
            time.sleep(0.4)
            return Reply({"items": [{"id": {"videoId": v["id"]}}]} if url.endswith("/search") else {"items": [v]})
        self.http(slow)
        results, gate = [], threading.Barrier(5)

        def work():
            with app.app_context():
                gate.wait(10)
                results.append(len(YT.recommend_videos("docker")["videos"]))
                db.session.remove()
        threads = [threading.Thread(target=work) for _ in range(5)]
        [t.start() for t in threads]
        [t.join(40) for t in threads]
        self.assertEqual((results, len(self.searches())), ([1] * 5, 1))


class GitHubTests(Base):
    def github(self, *repos, readme=5000):
        self.http(lambda url, p, h: Reply({"items": list(repos)}) if "/search/" in url else Reply({"size": readme}))

    def names(self, skill, n=3):
        return [p["name"] for p in GH.search_github_projects(skill, n)]

    def test_unrelated_and_poor_repositories_are_left_out(self):
        self.github(repo("swati1024/torrents", "Flask torrents and course dumps", 9000, topics=["flask"]),
                    repo("a/zero", "Flask tutorial for beginners", 0),
                    repo("a/old", "Flask tutorial for beginners", archived=True),
                    repo("a/copy", "Flask tutorial for beginners", fork=True),
                    repo("mesh/radio", "Off-grid radio communication project example", 9000, topics=list("abcdefghi") + ["flask"]),
                    repo("a/flask-cn", "Flask 教程 tutorial for beginners"),
                    repo("b/flask-tutorial", "Build a Flask blog step by step, a tutorial for beginners"),
                    repo("b/flask-second", "Another Flask tutorial from the same author"),
                    repo("c/flask-examples", "Flask example applications with tests", 90))
        self.assertEqual(self.names("flask"), ["flask-tutorial", "flask-examples"])

    def test_soft_skills_get_no_repositories(self):
        self.github(repo("a/b", "communication tutorial project"))
        for skill in ("communication", "Leadership", "teamwork", "time management"):
            self.assertEqual(GH.search_github_projects(skill), [])
        self.assertEqual(self.calls, [])

    def test_undocumented_projects_fall_back_to_a_contextual_search(self):
        self.github(repo("b/flask-tutorial", "Flask tutorial for beginners"), readme=10)
        only, = GH.search_github_projects("flask")
        self.assertTrue(only["is_search_link"])
        self.assertIn("Flask%20Python%20web%20framework", only["url"])

    def test_cached(self):
        self.github(repo("b/flask-tutorial", "Flask tutorial for beginners"))
        self.names("flask")
        n = len(self.calls)
        self.assertEqual(self.names("Flask"), ["flask-tutorial"])
        self.assertEqual(len(self.calls), n)

    def test_rejected_token_falls_back_to_public_search(self):
        r = repo("b/flask-tutorial", "Flask tutorial for beginners")
        self.http(lambda url, p, h: Reply({}, 401) if "Authorization" in h
                  else Reply({"items": [r]}) if "/search/" in url else Reply({"size": 5000}))
        self.assertEqual(self.names("flask"), ["flask-tutorial"])
        self.assertTrue(all("gh-secret" not in c[0] + str(c[1]) for c in self.calls))

    def test_rate_limit_pauses_all_lookups(self):
        self.http(lambda *a: Reply({}, 403, {"Retry-After": "30"}))
        self.assertTrue(GH.search_github_projects("flask")[0]["is_search_link"])
        n = len(self.calls)
        GH.search_github_projects("django")
        self.assertEqual(len(self.calls), n)

    def test_curated_links(self):
        self.github()
        links = [p["url"] for projects in GH.CURATED_PROJECTS.values() for p in projects]
        self.assertEqual(len(links), len(set(links)))
        self.assertFalse(any("awesome-sql" in u or "turtle" in u for u in links))
        self.assertEqual(len(GH.search_github_projects("SQL")), 2)
        self.assertEqual(self.calls, [])


class RoadmapVideoEndpointTests(Base):
    def setUp(self):
        super().setUp()
        self.sid = make_student("vid@x.edu")
        self.days = [StudyPlan(student_id=self.sid, skill_name="docker", day_number=i, topic=f"Docker topic {i}",
                               resource_link="YouTube: Docker volumes", is_completed=i == 1) for i in (1, 2, 3, 4)]
        db.session.add_all(self.days)
        db.session.commit()
        self.ids = [d.id for d in self.days]
        self.c = app.test_client()

    def test_videos_for_a_day(self):
        self.assertEqual(self.c.get(f"/api/student/roadmap/days/{self.ids[0]}/videos").status_code, 401)
        login(self.c, "vid@x.edu")
        self.youtube(video("a", "Docker volumes tutorial"))
        body = self.c.get(f"/api/student/roadmap/days/{self.ids[0]}/videos").get_json()
        self.assertEqual((body["status"], body["level"], len(body["videos"])), ("ok", "beginner", 1))
        self.assertEqual(self.c.get(f"/api/student/roadmap/days/{self.ids[3]}/videos").get_json()["level"], "intermediate")
        db.session.expire_all()
        self.assertEqual([d.is_completed for d in StudyPlan.query.order_by(StudyPlan.day_number)], [True, False, False, False])

    def test_other_students_days_are_not_reachable(self):
        make_student("other@x.edu")
        login(self.c, "other@x.edu")
        self.assertEqual(self.c.get(f"/api/student/roadmap/days/{self.ids[0]}/videos").status_code, 404)

    def test_new_lookups_are_limited_per_student_but_cached_ones_are_not(self):
        login(self.c, "vid@x.edu")
        self.youtube(video("a", "Docker volumes tutorial"))
        rate_limit.reset("youtube_lookup:")
        self.addCleanup(rate_limit.reset, "youtube_lookup:")
        with mock.patch("routes.student.MAX_VIDEO_LOOKUPS_PER_DAY", 1), \
                mock.patch.dict(app.config, {"RATELIMIT_ENABLED": True}):
            urls = [f"/api/student/roadmap/days/{i}/videos" for i in self.ids]
            self.assertEqual(self.c.get(urls[0]).get_json()["status"], "ok")
            self.assertEqual(self.c.get(urls[1]).get_json()["status"], "limited")
            self.assertEqual(self.c.get(urls[0]).get_json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
