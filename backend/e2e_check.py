"""
End-to-end feature check against the RUNNING SkillBridge servers.

Usage (backend on :5000 and frontend on :3000 must be running):
    cd backend && python e2e_check.py

Creates two throw-away student accounts (deleted at the end) and logs in as the
seeded admin account (admin@skillbridge.edu). Admin checks trigger one manual
job sync and one federated-learning round. Resume fixtures and the results
JSON are written to a temporary directory, not the repository.
"""
import io
import json
import os
import sys
import time
import uuid

import requests

_orig_request = requests.Session.request


class _Dead:
    status_code = 599
    text = ""
    content = b""

    def json(self):
        return {}


def _safe_request(self, *a, **kw):
    try:
        return _orig_request(self, *a, **kw)
    except requests.RequestException as e:
        print(f"   !! connection error: {type(e).__name__}", flush=True)
        return _Dead()


requests.Session.request = _safe_request

BASE = "http://127.0.0.1:5000"
FRONT = "http://localhost:3000"
import tempfile
OUT = tempfile.mkdtemp(prefix="skillbridge_e2e_")
RESULTS = []


def rec(area, feature, status, detail=""):
    RESULTS.append((area, feature, status, detail))
    mark = {"PASS": "PASS", "FAIL": "FAIL", "WARN": "WARN"}[status]
    print(f"[{mark}] {area:<18} {feature:<48} {detail}"[:220], flush=True)


def check(area, feature, cond, detail="", warn=False):
    rec(area, feature, "PASS" if cond else ("WARN" if warn else "FAIL"), detail)
    return cond


def timed(fn, *a, **kw):
    t = time.time()
    r = fn(*a, **kw)
    return r, round(time.time() - t, 1)


def js(r):
    try:
        return r.json()
    except Exception:
        return {}


# ── resume fixtures ──────────────────────────────────────────────────────
RESUME_LINES = [
    "Test Student",
    "SUMMARY",
    "Final-year B.Tech Computer Science student interested in backend and data roles.",
    "TECHNICAL SKILLS",
    "Python, JavaScript, React, SQL, Docker, Power BI",
    "PROJECTS",
    "Built a REST API in Python with Flask and PostgreSQL for a college event portal.",
    "Created a sales dashboard in Power BI for a student club.",
    "EXPERIENCE",
    "Software Intern at Acme Labs: used Git and Linux to deploy internal tools.",
    "CERTIFICATIONS",
    "AWS Cloud Practitioner",
    "EDUCATION",
    "B.Tech Computer Science, Example Institute of Technology, 2026",
]
EXPECTED_SKILLS = {"python", "javascript", "react", "sql", "docker", "power bi", "rest api", "flask",
                   "postgresql", "git", "linux", "aws"}


def make_docx(path):
    from docx import Document
    d = Document()
    for line in RESUME_LINES:
        d.add_paragraph(line)
    d.save(path)


def make_pdf(path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(path, pagesize=A4)
    y = 800
    for line in RESUME_LINES:
        c.drawString(50, y, line)
        y -= 18
    c.save()


def register(s, email):
    return s.post(f"{BASE}/api/auth/register", json={
        "name": "E2E Check", "email": email, "password": "e2e-password-123",
        "college": "Example Institute", "course": "B.Tech CSE", "year": "4",
        "target_career": "software engineer"})


def _remove_e2e_organisation(org_name):
    """The recruiter API has no 'delete organisation' (jobs keep students' application
    history), so the throw-away e2e organisation and its job are removed directly."""
    try:
        from app import app
        from extensions import db
        from models import (Organisation, JobListing, JobInvitation, CandidateShortlist, RecruiterProfile,
                            SkillVerificationRequest)
        with app.app_context():
            org = Organisation.query.filter_by(name=org_name).first()
            if not org:
                return
            jobs = JobListing.query.filter_by(organisation_id=org.id).all()
            SkillVerificationRequest.query.filter_by(organisation_id=org.id).delete()
            for j in jobs:
                JobInvitation.query.filter_by(job_id=j.id).delete()
                db.session.delete(j)
            CandidateShortlist.query.filter_by(organisation_id=org.id).delete()
            RecruiterProfile.query.filter_by(organisation_id=org.id).delete()
            db.session.delete(org)
            db.session.commit()
            check("Recruiter Portal", "Cleanup e2e organisation", True, f"{len(jobs)} job(s)")
    except Exception as e:  # cleanup must not hide the results
        check("Recruiter Portal", "Cleanup e2e organisation", False, str(e))


def main():
    pdf_path, docx_path = os.path.join(OUT, "e2e_resume.pdf"), os.path.join(OUT, "e2e_resume.docx")
    make_pdf(pdf_path)
    make_docx(docx_path)
    tag = uuid.uuid4().hex[:8]
    email_a, email_b = f"e2e_a_{tag}@example.com", f"e2e_b_{tag}@example.com"
    s = requests.Session()
    s2 = requests.Session()
    adm = requests.Session()

    # ── Infrastructure ───────────────────────────────────────────────────
    A = "Infrastructure"
    check(A, "Backend health", requests.get(f"{BASE}/api/health").status_code == 200)
    r = requests.get(FRONT)
    check(A, "Frontend serves app", r.status_code == 200 and '<div id="root">' in r.text)

    # ── Auth & security ──────────────────────────────────────────────────
    A = "Auth & security"
    r = register(s, email_a)
    check(A, "Register student", r.status_code == 201, f"HTTP {r.status_code}")
    r = s2.post(f"{BASE}/api/auth/register", json={"name": "X", "email": email_b, "password": "e2e-password-123",
                                                   "college": "c", "course": "c", "role": "admin"})
    check(A, "Register ignores role=admin", r.status_code == 201 and js(r)["student"]["role"] == "student",
          f"role={js(r).get('student', {}).get('role')}")
    check(A, "Weak password rejected", requests.post(f"{BASE}/api/auth/register", json={
        "name": "x", "email": f"weak_{tag}@example.com", "password": "123", "college": "c", "course": "c"}).status_code == 400)
    check(A, "Duplicate email rejected", register(requests.Session(), email_a).status_code == 409)
    check(A, "Wrong password rejected", requests.post(f"{BASE}/api/auth/login", json={
        "email": email_a, "password": "nope"}).status_code == 401)
    check(A, "Session /me", js(s.get(f"{BASE}/api/auth/me")).get("student", {}).get("email") == email_a)
    check(A, "Unauthenticated blocked", requests.get(f"{BASE}/api/student/skills").status_code == 401)
    check(A, "Student blocked from admin", s.get(f"{BASE}/api/admin/stats").status_code == 403)
    check(A, "Student blocked from manual sync", s.post(f"{BASE}/api/student/jobs/sync").status_code == 403)
    r = adm.post(f"{BASE}/api/auth/login", json={"email": "admin@skillbridge.edu", "password": "admin123"})
    admin_ok = check(A, "Admin login", r.status_code == 200 and js(r)["student"]["role"] == "admin")

    # ── Resume pipeline ──────────────────────────────────────────────────
    A = "Resume"
    for label, path, mime in [("PDF", pdf_path, "application/pdf"),
                              ("DOCX", docx_path,
                               "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]:
        with open(path, "rb") as f:
            r = s.post(f"{BASE}/api/student/upload_resume", files={"resume": (os.path.basename(path), f, mime)})
        ok = check(A, f"Upload {label}", r.status_code == 201, f"HTTP {r.status_code}")
        rid = js(r).get("resume", {}).get("id")
        if not ok:
            continue
        r = s.post(f"{BASE}/api/student/parse_resume/{rid}")
        check(A, f"Parse {label}", r.status_code == 200 and js(r).get("text_length", 0) > 300,
              f"{js(r).get('text_length')} chars")
        r = s.post(f"{BASE}/api/student/extract_skills/{rid}")
        found = {sk["skill_name"] for sk in js(r).get("skills", [])}
        check(A, f"Extract skills {label} (exact set)", found == EXPECTED_SKILLS,
              f"missing={sorted(EXPECTED_SKILLS - found)} extra={sorted(found - EXPECTED_SKILLS)}")
        resume_id = rid
    with open(os.path.join(OUT, "bad.txt"), "w") as f:
        f.write("hello")
    with open(os.path.join(OUT, "bad.txt"), "rb") as f:
        check(A, "Reject non-PDF/DOCX", s.post(f"{BASE}/api/student/upload_resume",
                                               files={"resume": ("bad.txt", f, "text/plain")}).status_code == 400)
    skills = js(s.get(f"{BASE}/api/student/skills"))
    sk_list = skills.get("skills") or skills.get("all_skills") or []
    if isinstance(skills, dict) and not sk_list:
        for v in skills.values():
            if isinstance(v, list) and v and isinstance(v[0], dict) and "skill_name" in v[0]:
                sk_list = v
                break
    by_name = {x["skill_name"]: x for x in sk_list}
    check(A, "No duplicate skills after 2 uploads", len(sk_list) == len(by_name) == len(EXPECTED_SKILLS),
          f"{len(sk_list)} rows")
    ev = {n: by_name[n].get("evidence_strength") for n in ("flask", "docker", "aws") if n in by_name}
    check(A, "Evidence strength per skill", ev == {"flask": "applied", "docker": "listed_only", "aws": "supporting"},
          str(ev))
    check(A, "Explanations present", all(x.get("extraction_explanation") for x in sk_list))
    r = s2.post(f"{BASE}/api/student/parse_resume/{resume_id}")
    check(A, "Other user cannot parse my resume", r.status_code == 404)

    # ── Quiz / verification ──────────────────────────────────────────────
    A = "Skill verification"
    py = by_name.get("python")
    r, t = timed(s.get, f"{BASE}/api/student/get_quiz/{py['id']}", timeout=180)
    quiz = js(r)
    qs = quiz.get("questions", [])
    check(A, "Get quiz (python)", r.status_code == 200 and len(qs) >= 5, f"{len(qs)} questions, {t}s")
    if qs:
        check(A, "Answers not leaked to client", all("correct_answer" not in q for q in qs))
        check(A, "Difficulty mix", len({q.get("difficulty") for q in qs}) >= 2,
              str(sorted({str(q.get('difficulty')) for q in qs})))
        r = s.post(f"{BASE}/api/student/submit_quiz/{py['id']}", json={"answers": {str(qs[0]["id"]): "A"}})
        check(A, "Partial quiz rejected", r.status_code == 400)
        r = s.post(f"{BASE}/api/student/submit_quiz/{py['id']}", json={"answers": {str(q["id"]): "A" for q in qs}})
        body = js(r)
        check(A, "Full quiz scored + review", r.status_code == 201 and len(body.get("review", [])) == len(qs),
              f"score={body.get('quiz_score_percent')}% proficiency={body.get('proficiency')}")
    r = s.get(f"{BASE}/api/student/get_quiz/{py['id']}")
    check(A, "Other user cannot quiz my skill", s2.get(f"{BASE}/api/student/get_quiz/{py['id']}").status_code == 404)
    r = s.get(f"{BASE}/api/student/assessments")
    check(A, "Assessment history", r.status_code == 200)
    r = s.get(f"{BASE}/api/student/verified_skill_profile")
    check(A, "Verified skill profile", r.status_code == 200)

    # ── Career guidance ──────────────────────────────────────────────────
    A = "Career guidance"
    r = s.post(f"{BASE}/api/student/set_target_career", json={"target_career": "data analyst"})
    check(A, "Set target career", r.status_code == 200)
    r, t = timed(s.post, f"{BASE}/api/student/analyze_skill_gap", timeout=180)
    gap = js(r)
    check(A, "Skill gap analysis", r.status_code == 200, f"{t}s keys={list(gap)[:6]}")
    r = s.get(f"{BASE}/api/student/readiness_breakdown")
    rb = js(r)
    check(A, "Readiness breakdown", r.status_code == 200, json.dumps(rb)[:150])
    r, t = timed(s.get, f"{BASE}/api/student/career_recommendations", timeout=180)
    recs = js(r)
    check(A, "Career recommendations", r.status_code == 200, f"{t}s")
    check(A, "Recommendations link to a jobs domain",
          any(x.get("job_domain") for x in recs.get("recommendations", [])),
          str([(x.get("career"), x.get("job_domain")) for x in recs.get("recommendations", [])][:3]))
    check(A, "Readiness links to a jobs domain", "job_domain" in rb and "target_career_set" in rb, str(rb.get("job_domain")))
    r = s.get(f"{BASE}/api/student/career_recommendation/data analyst", timeout=180)
    check(A, "Single career recommendation", r.status_code == 200)
    r = s.post(f"{BASE}/api/student/compare_careers", json={"careers": ["data analyst", "software engineer"]}, timeout=180)
    check(A, "Compare careers", r.status_code == 200)
    r = s.post(f"{BASE}/api/student/simulate_paths", json={"career_names": ["data analyst", "data scientist"]}, timeout=180)
    check(A, "Simulate career paths", r.status_code == 200)
    r = s.get(f"{BASE}/api/student/career_insights")
    check(A, "Career insights", r.status_code == 200)

    # ── Roadmap ──────────────────────────────────────────────────────────
    A = "Roadmap"
    r, t = timed(s.post, f"{BASE}/api/student/generate_roadmap", timeout=300)
    check(A, "Generate roadmap", r.status_code in (200, 201), f"HTTP {r.status_code} {t}s {str(js(r))[:120]}")
    r = s.get(f"{BASE}/api/student/get_roadmap")
    rm = js(r)
    groups = rm.get("roadmap") or []
    plans = [d for g in groups for d in g.get("days", [])]
    check(A, "Get roadmap", r.status_code == 200 and len(plans) > 0, f"{len(groups)} skills, {len(plans)} days")
    order = [g["skill"] for g in groups]
    missing_req = gap.get("missing_required", [])
    missing_all = set(missing_req) | set(gap.get("missing_nice_to_have", []))
    check(A, "Roadmap covers exactly the gaps", set(order) == missing_all,
          f"roadmap={order}")
    n_req = len(missing_req)
    check(A, "Required gaps come first", set(order[:n_req]) == set(missing_req),
          f"first {n_req}: {order[:n_req]}")
    on_resume = [g["skill"] for g in groups if g.get("already_on_resume")]
    check(A, "Flags gaps already on resume", set(on_resume) == (missing_all & EXPECTED_SKILLS),
          f"flagged={on_resume}")
    print("   roadmap sample:", [(g["skill"], g.get("category"), g["days"][0].get("topic")) for g in groups[:4]], flush=True)
    if plans and isinstance(plans[0], dict) and plans[0].get("id"):
        r = s.post(f"{BASE}/api/student/complete_roadmap_day/{plans[0]['id']}")
        check(A, "Complete a roadmap day", r.status_code == 200)
        check(A, "Other user cannot complete my day",
              s2.post(f"{BASE}/api/student/complete_roadmap_day/{plans[0]['id']}").status_code == 404)

    # ── Progress, badges, salary ─────────────────────────────────────────
    A = "Progress & salary"
    check(A, "Progress history", s.get(f"{BASE}/api/student/progress_history").status_code == 200)
    check(A, "Badges", s.get(f"{BASE}/api/student/badges").status_code == 200)
    r = s.post(f"{BASE}/api/student/simulate_salary", json={"additional_skills": ["docker", "aws"]})
    sal = js(r)
    txt = json.dumps(sal)
    check(A, "Salary simulation", r.status_code == 200, txt[:140])
    check(A, "Salary labelled as estimate", "Illustrative" in txt or "is_estimate" in txt, "", warn=True)

    # ── RAG / assistant ──────────────────────────────────────────────────
    A = "RAG assistant"
    r, t = timed(s.post, f"{BASE}/api/student/ask_assistant",
                 json={"question": "Which skills does a data analyst need?"}, timeout=180)
    a = js(r)
    check(A, "Ask assistant", r.status_code == 200 and len(str(a.get("answer", ""))) > 20,
          f"{t}s is_rag={a.get('is_rag')} sources={len(a.get('retrieved_sources') or [])} provider={a.get('provider') or a.get('ai_provider')}")
    r, t = timed(s.post, f"{BASE}/api/student/ask_assistant",
                 json={"question": "What is the best chocolate cake recipe?"}, timeout=180)
    a = js(r)
    check(A, "Off-topic: no career sources cited", r.status_code == 200 and not a.get("retrieved_sources"),
          f"sources={len(a.get('retrieved_sources') or [])}", warn=True)
    r = s.post(f"{BASE}/api/student/rag/analyze_resume/{resume_id}", json={}, timeout=180)
    check(A, "RAG resume analysis", r.status_code == 200, f"HTTP {r.status_code}")
    r = s.post(f"{BASE}/api/student/rag/match_job", json={"job_description":
               "Data analyst role requiring SQL, Excel, Power BI and statistics."}, timeout=180)
    check(A, "RAG job match", r.status_code == 200, f"HTTP {r.status_code}")
    r = s.post(f"{BASE}/api/student/rag/explain_gap", json={"career": "data analyst"}, timeout=180)
    check(A, "RAG explain gap", r.status_code == 200, f"HTTP {r.status_code}")
    check(A, "RAG catalog", s.get(f"{BASE}/api/student/rag/catalog").status_code == 200)

    # ── Jobs ─────────────────────────────────────────────────────────────
    A = "Jobs"
    r = s.get(f"{BASE}/api/student/jobs", params={"per_page": 5, "sort": "recent"})
    d = js(r)
    jobs = d.get("jobs", [])
    check(A, "Search + pagination", r.status_code == 200 and d.get("total", 0) > 0 and len(jobs) <= 5,
          f"total={d.get('total')} pages={d.get('pages')}")
    check(A, "No demo listings in results", all(not j["is_sample"] for j in jobs))
    check(A, "Freshness + source on each job", all(j.get("freshness") and j.get("source") for j in jobs))
    check(A, "Match score attached", all("match_score" in j for j in jobs))
    dates = [j["posting_date"] for j in jobs if j["posting_date"]]
    check(A, "Sort by recent", dates == sorted(dates, reverse=True))
    filt_ok = True
    for params, pred in [
        ({"opportunity": "internship"}, lambda j: j["job_type"] == "Internship"),
        ({"work_arrangement": "Remote"}, lambda j: j["work_arrangement"] == "Remote"),
        ({"date_posted": "7d"}, lambda j: j["freshness"]["posted_days_ago"] is not None and j["freshness"]["posted_days_ago"] <= 7),
        ({"skill": "python"}, lambda j: "python" in j["required_skills"] + j["preferred_skills"]),
        ({"entry_level": "true"}, lambda j: j["is_entry_level"] or j["job_type"] == "Internship"),
    ]:
        res = js(s.get(f"{BASE}/api/student/jobs", params={**params, "per_page": 50})).get("jobs", [])
        good = all(pred(j) for j in res)
        filt_ok &= good
        check(A, f"Filter {list(params)[0]}", good, f"{len(res)} results")
    r = s.get(f"{BASE}/api/student/jobs", params={"sort": "match", "per_page": 10})
    ms = [j["match_score"] for j in js(r).get("jobs", []) if j["match_score"] is not None]
    check(A, "Sort by best match", ms == sorted(ms, reverse=True), f"top={ms[:3]}")
    if jobs:
        jid = jobs[0]["id"]
        check(A, "Job detail", s.get(f"{BASE}/api/student/jobs/{jid}").status_code == 200)
        r, t = timed(s.get, f"{BASE}/api/student/jobs/{jid}/match", timeout=120)
        m = js(r)
        check(A, "Explainable match", r.status_code == 200 and "match_reasons" in m, f"{t}s score={m.get('match_score')}")
        check(A, "Save job", s.post(f"{BASE}/api/student/jobs/save", json={"job_id": jid}).status_code == 200)
        check(A, "Saved list", jid in [x["id"] for x in js(s.get(f"{BASE}/api/student/jobs/saved"))["saved_jobs"]])
        check(A, "Saved list private", jid not in [x["id"] for x in js(s2.get(f"{BASE}/api/student/jobs/saved"))["saved_jobs"]])
        check(A, "Unsave job", s.post(f"{BASE}/api/student/jobs/unsave", json={"job_id": jid}).status_code == 200)
        r = s.post(f"{BASE}/api/student/jobs/{jid}/apply", json={"cover_note": "e2e"})
        check(A, "Track application", r.status_code == 201)
        check(A, "Duplicate application blocked",
              js(s.post(f"{BASE}/api/student/jobs/{jid}/apply", json={})).get("status") == "already_applied")
        check(A, "Applications list", js(s.get(f"{BASE}/api/student/jobs/applied")).get("total_count") == 1)
        check(A, "Withdraw application", s.post(f"{BASE}/api/student/jobs/{jid}/withdraw").status_code == 200)
        if len(jobs) >= 2:
            r = s.post(f"{BASE}/api/student/jobs/compare", json={"job_ids": [jobs[0]["id"], jobs[1]["id"]]})
            check(A, "Compare jobs", r.status_code == 200 and len(js(r).get("jobs", [])) == 2)
    qm = js(s.get(f"{BASE}/api/student/jobs/quality_metrics"))
    check(A, "Data-source metrics", "next_scheduled_sync" in qm and "listings_by_status" in qm,
          f"last_success={qm.get('last_successful_sync')} next={qm.get('next_scheduled_sync')}")
    configured = {a['health']['provider']: a['health']['configured'] for a in qm.get('adapters', [])}
    check(A, "Adzuna configured", configured.get("adzuna"), "credentials not set", warn=True)
    check(A, "Jooble configured", configured.get("jooble"), "credentials not set", warn=True)
    india = js(s.get(f"{BASE}/api/student/jobs", params={"region": "india"})).get("total", 0)
    check(A, "Real Indian listings available", india > 0, f"{india} listings", warn=True)

    # ── Preferences & alerts ─────────────────────────────────────────────
    A = "Preferences/alerts"
    r = s.put(f"{BASE}/api/student/job_preferences", json={"preferred_locations": ["Bengaluru", "Mangaluru"],
                                                          "work_modes": ["Remote", "Hybrid"], "experience_years": 0})
    check(A, "Save preferences", r.status_code == 200)
    check(A, "Read preferences", js(s.get(f"{BASE}/api/student/job_preferences"))["preferences"]["preferred_locations"]
          == ["Bengaluru", "Mangaluru"])
    r = s.post(f"{BASE}/api/student/job_alerts", json={"name": "Data roles", "roles": ["data analyst"],
                                                       "locations": ["remote"], "frequency": "daily"})
    aid = js(r).get("alert", {}).get("id")
    check(A, "Create alert", r.status_code == 201)
    check(A, "Invalid alert rejected", s.post(f"{BASE}/api/student/job_alerts", json={"name": "x"}).status_code == 400)
    check(A, "Update alert", s.put(f"{BASE}/api/student/job_alerts/{aid}", json={"is_active": False}).status_code == 200)
    check(A, "Other user cannot edit alert", s2.put(f"{BASE}/api/student/job_alerts/{aid}", json={"name": "x"}).status_code == 404)
    check(A, "Notifications", s.get(f"{BASE}/api/student/job_alerts/notifications").status_code == 200)
    check(A, "Mark read", s.post(f"{BASE}/api/student/job_alerts/notifications/read", json={}).status_code == 200)
    check(A, "Delete alert", s.delete(f"{BASE}/api/student/job_alerts/{aid}").status_code == 200)

    # ── Interview prep ───────────────────────────────────────────────────
    A = "Interview prep"
    r, t = timed(s.post, f"{BASE}/api/student/interview/start", json={"target_role": "Data Analyst", "question_count": 5},
                 timeout=300)
    iv = js(r)
    sess = iv.get("session") or iv
    sid = sess.get("session_id") or sess.get("id") or iv.get("session_id")
    qlist = sess.get("questions") or iv.get("questions") or []
    check(A, "Start session", r.status_code == 200 and len(qlist) == 5, f"{t}s {len(qlist)} questions")
    if sid and qlist:
        q0 = qlist[0]
        r, t = timed(s.post, f"{BASE}/api/student/interview/answer", json={
            "session_id": sid, "question_id": q0.get("id"), "question_index": q0.get("question_index", 0),
            "answer": "I would use SQL joins and group by to aggregate sales, then visualise trends in Power BI."},
            timeout=300)
        check(A, "Evaluate answer", r.status_code == 200 and "overall_score" in json.dumps(js(r)), f"{t}s")
        check(A, "Session detail", s.get(f"{BASE}/api/student/interview/session/{sid}").status_code == 200)
        check(A, "Other user cannot read session", s2.get(f"{BASE}/api/student/interview/session/{sid}").status_code in (403, 404))
    check(A, "History", s.get(f"{BASE}/api/student/interview/history").status_code == 200)

    # ── Resume optimizer ─────────────────────────────────────────────────
    A = "Resume optimizer"
    check(A, "Careers list", s.get(f"{BASE}/api/student/resume_optimizer/careers").status_code == 200)
    check(A, "My resumes", s.get(f"{BASE}/api/student/resume_optimizer/my_resumes").status_code == 200)
    r, t = timed(s.post, f"{BASE}/api/student/resume_optimizer/analyze", data={"target_career": "data analyst"}, timeout=300)
    an = js(r)
    check(A, "Analyze resume", r.status_code == 200 and "match_analysis" in an,
          f"{t}s score={an.get('match_analysis', {}).get('match_score')}")
    sections = an.get("optimized_sections") or {"contact": {"name": "E2E"}, "summary": "x", "skills": ["Python"],
                                                 "experience": [], "education": []}
    r = s.post(f"{BASE}/api/student/resume_optimizer/export_pdf", json={"sections": sections})
    check(A, "Export PDF", r.status_code == 200 and r.content[:4] == b"%PDF", f"{len(r.content)} bytes")
    r = s.post(f"{BASE}/api/student/resume_optimizer/export_docx", json={"sections": sections})
    check(A, "Export DOCX", r.status_code == 200 and r.content[:2] == b"PK", f"{len(r.content)} bytes")

    # ── AI providers, privacy, FL ────────────────────────────────────────
    A = "AI / privacy / FL"
    prov = js(s.get(f"{BASE}/api/student/ai_providers"))
    check(A, "AI providers list", bool(prov.get("providers")))
    check(A, "Select AI provider", s.post(f"{BASE}/api/student/ai_providers/select",
                                          json={"provider_key": "gemini"}).status_code == 200)
    pi = js(s.get(f"{BASE}/api/student/privacy_info"))
    check(A, "Privacy info (no DP claim)", "Guaranteed" not in json.dumps(pi) and bool(pi.get("guarantees")))
    fs = js(s.get(f"{BASE}/api/student/federated_status"))
    check(A, "Student FL status", s.get(f"{BASE}/api/student/federated_status").status_code == 200, json.dumps(fs)[:100])

    # ── Admin ────────────────────────────────────────────────────────────
    A = "Admin"
    if admin_ok:
        st = js(adm.get(f"{BASE}/api/admin/stats"))
        check(A, "Stats", "total_students" in st)
        check(A, "Students list", adm.get(f"{BASE}/api/admin/students").status_code == 200)
        ov = js(adm.get(f"{BASE}/api/admin/jobs/overview"))
        check(A, "Jobs overview", "schedule" in ov and "providers" in ov,
              f"jobs={ov.get('totals', {}).get('jobs_total')} next={ov.get('schedule', {}).get('next_scheduled_sync')}")
        check(A, "Sync runs", adm.get(f"{BASE}/api/admin/jobs/runs").status_code == 200)
        r, t = timed(adm.post, f"{BASE}/api/admin/jobs/sync", timeout=300)
        run = js(r).get("run", {})
        check(A, "Manual sync", r.status_code in (200, 409) and run.get("status") in ("success", "partial", "skipped"),
              f"{t}s status={run.get('status')} new={run.get('inserted_count')} upd={run.get('updated_count')}")
        logs = js(adm.get(f"{BASE}/api/admin/audit_logs")).get("logs", [])
        check(A, "Audit log records manual sync", any(l["action"] == "jobs.manual_sync" for l in logs))
        h = js(adm.get(f"{BASE}/api/admin/system/health"))
        check(A, "System health", "ai_services" in h and "models" in h)
        check(A, "FL nodes are simulated", all("Simulated" in n["name"] for n in js(adm.get(f"{BASE}/api/admin/federated/nodes"))["nodes"]))
        r = adm.post(f"{BASE}/api/admin/federated/train")
        fl = js(r).get("data", {})
        check(A, "FL round (measured, no epsilon)", r.status_code == 200 and fl.get("privacy_guarantee") is None,
              f"acc={fl.get('global_accuracy')}")
        rounds = js(adm.get(f"{BASE}/api/admin/federated/rounds"))["rounds"]
        check(A, "FL rounds history", bool(rounds))
        check(A, "FL round detail", adm.get(f"{BASE}/api/admin/federated/round/{rounds[-1]['round_number']}").status_code == 200)
        check(A, "FL status", adm.get(f"{BASE}/api/admin/federated/status").status_code == 200)

    # ── Skill Passport ───────────────────────────────────────────────────
    A = "Skill Passport"
    r = s.get(f"{BASE}/api/passport/me")
    pp = js(r)
    check(A, "Passport loads", r.status_code == 200 and len(pp.get("skills", [])) == len(EXPECTED_SKILLS),
          f"{len(pp.get('skills', []))} skills counts={ {k: v for k, v in pp.get('status_counts', {}).items() if v} }")
    check(A, "Resume-only skills not verified",
          all(x["status"] != "verified" for x in pp.get("skills", []) if not x.get("assessment")))
    check(A, "Save profile", s.put(f"{BASE}/api/passport/me/profile", json={
        "headline": "E2E headline", "summary": "E2E summary", "github_url": "https://github.com/e2e"}).status_code == 200)
    check(A, "Unsafe URL rejected", s.put(f"{BASE}/api/passport/me/profile",
                                          json={"github_url": "javascript:alert(1)"}).status_code == 400)
    r = s.post(f"{BASE}/api/passport/me/skills", json={"skill_name": "Leadership"})
    check(A, "Add self-declared skill", r.status_code == 201)
    flask_id = next((x["id"] for x in pp.get("skills", []) if x["skill_name"] == "flask"), None)
    r = s.post(f"{BASE}/api/passport/me/evidence", json={"kind": "project", "title": "E2E API",
               "url": "https://github.com/e2e/api", "skill_ids": [flask_id]})
    evid = js(r).get("evidence", {}).get("id")
    check(A, "Add evidence", r.status_code == 201)
    flask_status = lambda: next(x["status"] for x in js(s.get(f"{BASE}/api/passport/me"))["skills"] if x["skill_name"] == "flask")
    check(A, "Evidence alone does not verify", flask_status() in ("evidence_submitted", "assessment_completed"), flask_status())
    check(A, "Request review", s.post(f"{BASE}/api/passport/me/evidence/{evid}/request_review").status_code == 200)
    check(A, "Other user cannot edit evidence",
          s2.put(f"{BASE}/api/passport/me/evidence/{evid}", json={"title": "x"}).status_code == 404)
    if admin_ok:
        q = js(adm.get(f"{BASE}/api/passport/admin/evidence"))["evidence"]
        check(A, "Admin sees review queue", evid in [e["id"] for e in q])
        r = adm.post(f"{BASE}/api/passport/admin/evidence/{evid}/review", json={"decision": "verified", "note": "e2e"})
        check(A, "Admin accepts evidence -> verified", r.status_code == 200 and flask_status() == "verified", flask_status())
    r = s.get(f"{BASE}/api/passport/me/pdf")
    check(A, "Owner PDF export", r.status_code == 200 and r.content[:4] == b"%PDF", f"{len(r.content)} bytes")
    check(A, "Share needs consent", s.post(f"{BASE}/api/passport/me/shares", json={"expires_in_days": 7}).status_code == 400)
    r = s.post(f"{BASE}/api/passport/me/shares", json={"consent": True, "expires_in_days": 7, "label": "e2e",
               "visibility": {"sections": {"profile": True, "skills": True, "projects": True}, "skill_filter": "all"}})
    sh = js(r)
    token = sh.get("url", "").rsplit("/", 1)[-1]
    check(A, "Create share link + QR", r.status_code == 201 and "<svg" in sh.get("qr_svg", "") and len(token) >= 43)
    anon = requests.Session()
    r = anon.get(f"{BASE}/api/passport/public/{token}")
    pub = js(r)
    raw = json.dumps(pub)
    check(A, "Public view works without login", r.status_code == 200 and pub.get("profile", {}).get("headline") == "E2E headline")
    check(A, "Public view hides email/ids/hidden sections",
          email_a not in raw and '"id"' not in raw and "career_interests" not in pub and "education" not in pub)
    r = anon.get(f"{BASE}/api/passport/public/{token}/pdf")
    check(A, "Public PDF", r.status_code == 200 and r.content[:4] == b"%PDF")
    r = anon.get(f"{FRONT}/passport/{token}")
    check(A, "Frontend serves public passport route", r.status_code == 200 and '<div id="root">' in r.text, warn=True)
    log = js(s.get(f"{BASE}/api/passport/me/shares/{sh['share']['id']}/access_log"))
    check(A, "Access history", [l["event"] for l in log.get("access_log", [])] == ["pdf", "view"])
    check(A, "Other user cannot revoke", s2.post(f"{BASE}/api/passport/me/shares/{sh['share']['id']}/revoke").status_code == 404)
    check(A, "Revoke link", s.post(f"{BASE}/api/passport/me/shares/{sh['share']['id']}/revoke").status_code == 200)
    check(A, "Revoked link blocked", anon.get(f"{BASE}/api/passport/public/{token}").status_code == 410)
    check(A, "Unknown token 404", anon.get(f"{BASE}/api/passport/public/{'x' * 43}").status_code == 404)

    # ── Recruiter portal ─────────────────────────────────────────────────
    A = "Recruiter Portal"
    rec = requests.Session()
    org_name = f"E2E Check Org {tag}"
    r = rec.post(f"{BASE}/api/auth/register_recruiter", json={
        "name": "E2E Recruiter", "email": f"e2e_r_{tag}@example.com", "password": "e2e-password-123",
        "role": "admin", "organisation": {"name": org_name, "website": "https://example.com"}})
    check(A, "Register recruiter (role fixed)", r.status_code == 201 and js(r)["student"]["role"] == "recruiter",
          f"HTTP {r.status_code}")
    check(A, "Recruiter blocked from student API", rec.get(f"{BASE}/api/student/skills").status_code == 403)
    check(A, "Recruiter blocked from passport owner API", rec.get(f"{BASE}/api/passport/me").status_code == 403)
    check(A, "Student blocked from recruiter API", s.get(f"{BASE}/api/recruiter/me").status_code == 403)
    me = js(rec.get(f"{BASE}/api/recruiter/me"))
    check(A, "Organisation starts unverified", me.get("organisation", {}).get("verification_status") == "unverified")
    r = rec.post(f"{BASE}/api/recruiter/jobs", json={
        "title": f"E2E Data Engineer {tag}", "description": "Build data pipelines with Python and SQL on cloud tooling.",
        "location": "Bengaluru, Karnataka", "work_arrangement": "Hybrid", "job_type": "Full-time",
        "required_skills": ["Python", "SQL", "Kubernetes"], "preferred_skills": ["Docker"]})
    job = js(r).get("job", {})
    check(A, "Create job draft", r.status_code == 201 and job.get("status") == "draft")
    check(A, "Draft hidden from students", s.get(f"{BASE}/api/student/jobs/{job.get('id')}").status_code == 404)
    check(A, "Publish blocked until verified", rec.post(f"{BASE}/api/recruiter/jobs/{job.get('id')}/publish").status_code == 403)
    check(A, "Search blocked until verified", rec.get(f"{BASE}/api/recruiter/candidates/search?skills=python").status_code == 403)
    r = rec.post(f"{BASE}/api/recruiter/organisation/verification", json={"registration_id": "E2E-TEST"})
    check(A, "Request verification", r.status_code == 200 and js(r)["organisation"]["verification_status"] == "pending")
    if admin_ok:
        r = adm.post(f"{BASE}/api/recruiter/admin/organisations/{me['organisation']['id']}/review",
                     json={"decision": "verified", "note": "e2e"})
        check(A, "Admin verifies organisation", r.status_code == 200)
        r = rec.post(f"{BASE}/api/recruiter/jobs/{job['id']}/publish")
        check(A, "Publish job", r.status_code == 200 and js(r)["job"]["status"] == "active")
        lst = js(s.get(f"{BASE}/api/student/jobs", params={"origin": "employer", "query": tag}))["jobs"]
        check(A, "Student sees employer job", [j["id"] for j in lst] == [job["id"]]
              and lst[0]["accepts_in_app_applications"] and lst[0]["match_score"] is not None)
        check(A, "Apply needs consent", s.post(f"{BASE}/api/student/jobs/{job['id']}/apply",
                                               json={"contact_email": "e2e@example.com"}).status_code == 400)
        r = s.post(f"{BASE}/api/student/jobs/{job['id']}/apply", json={
            "share_consent": True, "contact_email": "e2e.apply@example.com",
            "share_visibility": {"sections": {"skills": True, "projects": True, "assessments": True},
                                 "skill_filter": "all"}})
        app_id = js(r).get("application", {}).get("id")
        check(A, "Apply with consent", r.status_code == 201 and js(r)["application"]["stage"] == "new")
        appl = js(rec.get(f"{BASE}/api/recruiter/jobs/{job['id']}/applicants"))["applicants"]
        ok = check(A, "Applicant listed with report", len(appl) == 1 and appl[0]["report"] is not None)
        if ok:
            ref = appl[0]["candidate_ref"]
            r = rec.get(f"{BASE}/api/recruiter/candidates/{ref}", params={"job_id": job["id"]})
            prof = js(r)
            check(A, "Candidate profile + match report", r.status_code == 200 and prof["report"]["summary"]["required_total"] == 3,
                  f"missing={prof.get('report', {}).get('summary', {}).get('missing_mandatory')}")
            check(A, "Only shared sections, no account email",
                  set(prof["passport"]["sections"]) == {"skills", "projects", "assessments"} and email_a not in r.text)
            other = ("y" if ref[0] == "x" else "x") + ref[1:]     # must differ even if the ref starts with x
            check(A, "Other user's ref is not accessible", rec.get(f"{BASE}/api/recruiter/candidates/{other}").status_code == 404)
            r = rec.post(f"{BASE}/api/recruiter/applications/{app_id}/stage", json={"stage": "shortlisted", "message": "e2e"})
            check(A, "Move to shortlisted", r.status_code == 200)
            upd = js(s.get(f"{BASE}/api/candidate/updates"))
            check(A, "Student sees stage update", upd["application_updates"][0]["to_stage"] == "shortlisted")
            acc = js(s.get(f"{BASE}/api/candidate/access"))
            check(A, "Student sees who viewed profile", acc["access_log"][0]["organisation"] == org_name)
            r = rec.post(f"{BASE}/api/recruiter/candidates/{ref}/notes", json={"body": "e2e internal"})
            check(A, "Internal note", r.status_code == 201 and "e2e internal" not in json.dumps(js(s.get(f"{BASE}/api/candidate/updates"))))

            # ── Skill verification request: recruiter asks, student consents and verifies ──
            V = "Verification requests"
            prof = js(rec.get(f"{BASE}/api/recruiter/candidates/{ref}", params={"job_id": job["id"]}))
            requestable = [x["skill_name"] for x in prof.get("requestable_skills", [])]
            check(V, "Profile lists unverified shared skills", prof.get("can_request_verification") is True
                  and len(requestable) > 0 and not any(x["status"] == "verified" for x in prof["requestable_skills"]),
                  f"{requestable[:6]}")
            if len(requestable) >= 2:
                target, other = requestable[0], requestable[1]
                r = rec.post(f"{BASE}/api/recruiter/candidates/{ref}/verification_requests",
                             json={"skills": [target, "skill-the-student-does-not-share"], "job_id": job["id"],
                                   "message": "e2e: please verify"})
                body = js(r)
                check(V, "Recruiter requests a shared skill", r.status_code == 201 and len(body.get("requests", [])) == 1
                      and body["skipped"][0]["reason"].startswith("Not shown"), f"HTTP {r.status_code}")
                r = rec.post(f"{BASE}/api/recruiter/candidates/{ref}/verification_requests", json={"skills": [target]})
                check(V, "Duplicate request refused", r.status_code == 409)
                rec2 = requests.Session()
                check(V, "Signed-out caller refused", rec2.post(
                    f"{BASE}/api/recruiter/candidates/{ref}/verification_requests", json={"skills": [target]}).status_code == 401)
                check(V, "Student cannot send requests", s.post(
                    f"{BASE}/api/recruiter/candidates/{ref}/verification_requests", json={"skills": [target]}).status_code == 403)
                badge = js(s.get(f"{BASE}/api/candidate/updates/unread_count"))
                check(V, "Student badge counts the request", badge.get("verification_requests", 0) >= 1, str(badge))
                upd = js(s.get(f"{BASE}/api/candidate/updates"))
                item = next((v for v in upd.get("verification_requests", []) if v["skill_name"] == target), None)
                check(V, "Student is notified", item is not None and item["status"] == "pending"
                      and item["organisation"]["name"] == org_name and item["job_title"] == job["title"])
                check(V, "Other student cannot answer it", s2.post(
                    f"{BASE}/api/candidate/verification_requests/{item['id']}/respond",
                    json={"action": "accept"}).status_code in (403, 404))
                r = s.post(f"{BASE}/api/candidate/verification_requests/{item['id']}/respond",
                           json={"action": "accept", "note": "e2e: happy to"})
                check(V, "Student accepts", r.status_code == 200 and js(r)["request"]["status"] == "accepted")
                lst = js(rec.get(f"{BASE}/api/recruiter/verification_requests"))
                mine = next((x for x in lst.get("requests", []) if x["skill_name"] == target), {})
                check(V, "Recruiter sees acceptance", mine.get("status") == "accepted" and mine.get("unread")
                      and mine.get("student_note") == "e2e: happy to")
                rec.post(f"{BASE}/api/recruiter/verification_requests/read")
                if admin_ok and item.get("skill_id"):
                    r = s.post(f"{BASE}/api/passport/me/evidence", json={
                        "kind": "project", "title": f"E2E evidence for {target}",
                        "url": "https://github.com/example/e2e-project", "skill_ids": [item["skill_id"]]})
                    ev_id = js(r).get("evidence", {}).get("id")
                    r = s.post(f"{BASE}/api/passport/me/evidence/{ev_id}/request_review")
                    check(V, "Student submits evidence", r.status_code == 200)
                    still = js(rec.get(f"{BASE}/api/recruiter/verification_requests"))
                    check(V, "Pending review is not completion",
                          next(x for x in still["requests"] if x["skill_name"] == target)["status"] == "accepted")
                    r = adm.post(f"{BASE}/api/passport/admin/evidence/{ev_id}/review", json={"decision": "verified"})
                    check(V, "Reviewer accepts evidence", r.status_code == 200)
                    lst = js(rec.get(f"{BASE}/api/recruiter/verification_requests"))
                    done = next(x for x in lst["requests"] if x["skill_name"] == target)
                    check(V, "Recruiter told it is verified", done["status"] == "completed" and done["unread"]
                          and "evidence" in done["completed_via_label"], done.get("completed_via_label"))
                    dash = js(rec.get(f"{BASE}/api/recruiter/dashboard"))
                    check(V, "Dashboard shows the new answer", dash.get("verification_requests", {}).get("unread", 0) >= 1)
                    prof = js(rec.get(f"{BASE}/api/recruiter/candidates/{ref}", params={"job_id": job["id"]}))
                    shown = next((x for x in prof["passport"]["skills"] if x["skill_name"] == target), {})
                    check(V, "Passport shows the skill verified", shown.get("status") == "verified")
                    check(V, "Verified skill no longer requestable",
                          target not in [x["skill_name"] for x in prof.get("requestable_skills", [])])
                    check(V, "Student sees it completed", next(v for v in js(s.get(
                        f"{BASE}/api/candidate/verification_requests"))["requests"] if v["skill_name"] == target)["status"] == "completed")
                r = rec.post(f"{BASE}/api/recruiter/candidates/{ref}/verification_requests", json={"skills": [other]})
                rid = (js(r).get("requests") or [{}])[0].get("id")
                r = rec.post(f"{BASE}/api/recruiter/verification_requests/{rid}/cancel")
                check(V, "Recruiter cancels a request", r.status_code == 200)
                v = next(v for v in js(s.get(f"{BASE}/api/candidate/verification_requests"))["requests"] if v["id"] == rid)
                check(V, "Student sees it withdrawn", v["status"] == "cancelled")
                check(V, "Cancelled request cannot be accepted", s.post(
                    f"{BASE}/api/candidate/verification_requests/{rid}/respond", json={"action": "accept"}).status_code == 400)

            # ── Roadmap from a job's missing skills ──
            R = "Roadmap from jobs"
            m = js(s.get(f"{BASE}/api/student/jobs/{job['id']}/match"))
            missing = m.get("missing_mandatory_skills") or m.get("missing_preferred_skills") or []
            if missing:
                sk = missing[0]
                r, t = timed(s.post, f"{BASE}/api/student/roadmap/skills", json={"skill_name": sk, "job_id": job["id"]},
                             timeout=300)
                check(R, "Add a missing job skill", r.status_code in (200, 201) and js(r).get("on_roadmap") is True,
                      f"{sk}: HTTP {r.status_code} {t}s {js(r).get('message')}")
                r = s.post(f"{BASE}/api/student/roadmap/skills", json={"skill_name": sk.upper(), "job_id": job["id"]})
                check(R, "Same skill again is not duplicated", r.status_code == 200 and js(r).get("added") is False)
                rm = js(s.get(f"{BASE}/api/student/get_roadmap")).get("roadmap", [])
                check(R, "Skill appears once on the roadmap", sum(1 for g in rm if g["skill"].lower() == sk.lower()) == 1)
                m = js(s.get(f"{BASE}/api/student/jobs/{job['id']}/match"))
                check(R, "Match breakdown knows it is planned", sk.lower() in m.get("roadmap_skills", []))
            else:
                check(R, "Add a missing job skill", True, "no missing skill for this job (skipped)", warn=True)
            r = s.put(f"{BASE}/api/candidate/discovery", json={
                "is_discoverable": True, "consent": True,
                "visibility": {"sections": {"skills": True, "profile": True}, "skill_filter": "all"}})
            check(A, "Opt in to employer search", r.status_code == 200)
            res = js(rec.get(f"{BASE}/api/recruiter/candidates/search", params={"skills": "python"}))
            check(A, "Search finds opted-in student", any(c["candidate_ref"] == ref for c in res.get("candidates", [])))
            s.put(f"{BASE}/api/candidate/discovery", json={"is_discoverable": False})
            check(A, "Withdraw application", s.post(f"{BASE}/api/student/jobs/{job['id']}/withdraw").status_code == 200)
            check(A, "Access ends after withdraw + opt-out", rec.get(f"{BASE}/api/recruiter/candidates/{ref}").status_code == 404)
    for path in ("/recruiter", "/recruiter/register", "/employer-access", "/recruiter/verifications"):
        r = requests.get(f"{FRONT}{path}")
        check(A, f"Frontend serves {path}", r.status_code == 200 and '<div id="root">' in r.text, warn=True)
    r = rec.delete(f"{BASE}/api/student/account/delete", json={"confirmation": "DELETE_MY_ACCOUNT"})
    check(A, "Delete recruiter account", r.status_code == 200)

    # ── Account export / delete (cleanup) ────────────────────────────────
    A = "Account"
    ex = js(s.get(f"{BASE}/api/student/account/export"))
    resume_skills = [x for x in ex.get("skills", []) if x.get("source") != "self_declared"]
    check(A, "Export my data", ex.get("profile", {}).get("email") == email_a and len(resume_skills) == len(EXPECTED_SKILLS),
          f"{len(resume_skills)} resume skills of {len(ex.get('skills', []))}")
    check(A, "Export includes Skill Passport", len(ex.get("skill_passport", {}).get("evidence", [])) >= 1   # + 1 from the verification-request flow
          and "token" not in json.dumps(ex.get("skill_passport", {}).get("share_links", [])).replace("token_hint", ""))
    check(A, "Delete needs confirmation", s.delete(f"{BASE}/api/student/account/delete", json={}).status_code == 400)
    for sess_, em in ((s, email_a), (s2, email_b)):
        r = sess_.delete(f"{BASE}/api/student/account/delete", json={"confirmation": "DELETE_MY_ACCOUNT"})
        check(A, f"Delete account {em[:14]}", r.status_code == 200)
    check(A, "Deleted account cannot log in", requests.post(f"{BASE}/api/auth/login", json={
        "email": email_a, "password": "e2e-password-123"}).status_code == 401)
    s.post(f"{BASE}/api/auth/logout")
    _remove_e2e_organisation(org_name)

    # ── summary ──────────────────────────────────────────────────────────
    n = {k: sum(1 for r in RESULTS if r[2] == k) for k in ("PASS", "WARN", "FAIL")}
    print(f"\nSUMMARY: {n['PASS']} passed, {n['WARN']} warnings, {n['FAIL']} failed (of {len(RESULTS)})")
    json.dump(RESULTS, open(os.path.join(OUT, "e2e_results.json"), "w"), indent=1)
    print(f"Detailed results: {os.path.join(OUT, 'e2e_results.json')}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        n = {k: sum(1 for r in RESULTS if r[2] == k) for k in ("PASS", "WARN", "FAIL")}
        print(f"\nABORTED after {len(RESULTS)} checks: {n}")
        sys.exit(1)
