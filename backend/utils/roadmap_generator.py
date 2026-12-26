import os
import json
import logging
from types import SimpleNamespace

from extensions import db
from models import RoadmapTemplate
from utils import gemini_client, generation_state
from utils.gemini_client import DEFAULT_MODELS, is_timeout, make_client
from utils.skill_taxonomy import normalize_skill_name

client = None

def get_genai_client():
    global client
    if client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if api_key:
            client = make_client(api_key)
    return client

DAYS_BY_IMPORTANCE = {
    'High': 7,
    'Medium': 4,
}


def get_fallback_roadmap(skill_name, num_days):
    """
    Curated fallback curriculum in case Gemini API is unavailable or rate limited.
    """
    clean_skill = skill_name.strip().title()
    templates_7_days = [
        {"day_number": 1, "topic": f"Introduction to {clean_skill} & Environment Setup", "description": f"Understand core concepts, basic architecture, and set up the local tooling and environment for {clean_skill}.", "resource_hint": f"YouTube: {clean_skill} tutorial for beginners", "duration_hours": 1.5},
        {"day_number": 2, "topic": f"{clean_skill} Fundamentals & Syntax", "description": f"Learn foundational syntax, standard conventions, data handling, and essential operations in {clean_skill}.", "resource_hint": f"YouTube: {clean_skill} syntax and fundamentals crash course", "duration_hours": 2.0},
        {"day_number": 3, "topic": f"Intermediate Concepts & Core Operations", "description": f"Dive into functions, control flow, modules, and standard patterns used in real {clean_skill} projects.", "resource_hint": f"YouTube: {clean_skill} practical hands on guide", "duration_hours": 2.0},
        {"day_number": 4, "topic": f"Hands-on Mini Project with {clean_skill}", "description": f"Build a practical starter project applying what you have learned and solidify core competencies.", "resource_hint": f"YouTube: {clean_skill} beginner project step by step", "duration_hours": 2.5},
        {"day_number": 5, "topic": f"Debugging, Testing & Common Pitfalls", "description": f"Learn common error messages in {clean_skill}, debugging workflows, and basic unit testing.", "resource_hint": f"YouTube: {clean_skill} debugging and best practices", "duration_hours": 1.5},
        {"day_number": 6, "topic": f"Optimization, Tooling & Ecosystem", "description": f"Explore popular libraries, packages, performance optimization tips, and package managers for {clean_skill}.", "resource_hint": f"YouTube: {clean_skill} ecosystem and tools", "duration_hours": 2.0},
        {"day_number": 7, "topic": f"Capstone Project & Interview Prep", "description": f"Complete a portfolio-ready project showcasing {clean_skill} and review top technical interview questions.", "resource_hint": f"YouTube: {clean_skill} interview questions and answers", "duration_hours": 3.0}
    ]
    templates_4_days = [
        {"day_number": 1, "topic": f"{clean_skill} Fundamentals & Setup", "description": f"Understand core principles, basic terminology, and install necessary development tools for {clean_skill}.", "resource_hint": f"YouTube: {clean_skill} tutorial for beginners", "duration_hours": 1.5},
        {"day_number": 2, "topic": f"Key Concepts & Practical Exercises", "description": f"Practice primary syntax, data patterns, and common operations with hands-on coding exercises.", "resource_hint": f"YouTube: {clean_skill} crash course", "duration_hours": 2.0},
        {"day_number": 3, "topic": f"Working with Real-world Data & Libraries", "description": f"Learn how {clean_skill} integrates with real-world workflows, third-party libraries, and APIs.", "resource_hint": f"YouTube: {clean_skill} practical guide", "duration_hours": 2.0},
        {"day_number": 4, "topic": f"Mini Project & Skill Validation", "description": f"Complete a portfolio-level exercise to validate your skills and test your understanding.", "resource_hint": f"YouTube: {clean_skill} project tutorial", "duration_hours": 2.5}
    ]
    if num_days <= 4:
        return templates_4_days[:num_days]
    return templates_7_days[:num_days]


def generate_roadmap_days(skill_name, num_days):
    prompt = f"""
Create a {num_days}-day beginner learning plan for the skill "{skill_name}",
aimed at an Indian college student with no prior experience in it.

Rules:
- One entry per day, {num_days} entries total
- Each entry needs: a short topic title, a 1-2 sentence description of what
  to learn/practice that day, a resource_hint (a short phrase describing what
  to search for online, e.g. "YouTube: SQL joins explained"), and a realistic
  duration_hours (number, e.g. 1.5)
- Keep it practical and beginner-friendly, building up gradually

Return ONLY valid JSON in this exact format:

[
  {{"day_number": 1, "topic": "...", "description": "...",
    "resource_hint": "...", "duration_hours": 1.5}}
]
"""
    ai_client = get_genai_client()
    if not ai_client:
        return get_fallback_roadmap(skill_name, num_days)

    for model_name in DEFAULT_MODELS:
        try:
            response = ai_client.models.generate_content(
                model=model_name,
                contents=prompt
            )
            text = (response.text or "").strip()
            if text.startswith("```json"):
                text = text[7:]
            elif text.startswith("```"):
                text = text[3:]
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
            data = json.loads(text)
            if isinstance(data, list) and len(data) > 0:
                return data
        except Exception as e:
            logging.warning(f"Gemini model {model_name} error: {e}")
            if is_timeout(e):
                break  # a slow or unreachable API would time out again on the next model

    # If all AI models failed, return curated fallback
    return get_fallback_roadmap(skill_name, num_days)


def _generic_topics(skill_name):
    return {str(d["topic"]).casefold() for n in (4, 7) for d in get_fallback_roadmap(skill_name, n)}


def is_generic_plan(skill_name, days):
    """True if every day comes from the built-in template. Works for plans stored before the
    origin of a plan was tracked, because the template text is fixed."""
    topics = [str(getattr(d, "topic", None) or (d.get("topic") if isinstance(d, dict) else "") or "").casefold()
              for d in days]
    return bool(topics) and set(topics) <= _generic_topics(skill_name)


def _clean_days(data, num_days):
    """Validated, renumbered AI days that fit the database columns, or None if unusable."""
    days = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            return None
        topic, description = str(item.get("topic") or "").strip(), str(item.get("description") or "").strip()
        if not topic or not description:
            return None
        try:
            hours = min(8.0, max(0.25, float(item.get("duration_hours") or 1.5)))
        except (TypeError, ValueError):
            hours = 1.5
        days.append({"day_number": len(days) + 1, "topic": topic[:200], "description": description[:500],
                     "resource_hint": str(item.get("resource_hint") or topic).strip()[:300],
                     "duration_hours": hours})
    return days[:num_days] if len(days) >= num_days else None


class RoadmapPlan(list):
    """Days of one skill's plan plus where they come from:
    ai_generated (made for this request) | ai_cached (made earlier, reused) | fallback (built-in template)."""

    def __init__(self, days, source):
        super().__init__(days)
        self.source = source


def generation_key(skill_name):
    return f"roadmap:{normalize_skill_name(skill_name)}"[:200]


def _stored_days(skill_name):
    names = [normalize_skill_name(skill_name), skill_name.strip().lower()]
    rows = RoadmapTemplate.query.filter(db.func.lower(RoadmapTemplate.skill_name).in_(names)) \
        .order_by(RoadmapTemplate.day_number, RoadmapTemplate.id).all()
    for name in names:
        days = [r for r in rows if r.skill_name.lower() == name]
        if days:
            return days
    return []


def _cached_ai_plan(skill_name):
    days = _stored_days(skill_name)
    return RoadmapPlan(days, "ai_cached") if days and not is_generic_plan(days[0].skill_name, days) else None


def ensure_roadmap_template(skill_name, importance):
    """
    The learning plan for a skill. An AI plan is generated once and shared by every student.
    If the AI is unavailable the built-in template is returned but never stored as if it had
    been generated, so the AI plan is created on a later request - by one request at a time,
    and not before the cool-down after a failed attempt is over.

    Commits the session: call it before making other changes in a request.
    """
    plan = _cached_ai_plan(skill_name)
    if plan:
        return plan

    num_days = DAYS_BY_IMPORTANCE.get(importance, 4)
    key = generation_key(skill_name)
    owner = generation_state.begin(key)
    if owner is None:
        generation_state.wait_until_done(key)       # returns at once while cooling down
        return _cached_ai_plan(skill_name) or _fallback_plan(skill_name, num_days)

    try:
        plan = _cached_ai_plan(skill_name)          # the previous holder may have just finished
        if plan:
            generation_state.succeed(key, owner)
            return plan
        db.session.commit()                         # no open transaction during the slow call
        generated = _clean_days(generate_roadmap_days(skill_name, num_days), num_days)
        if generated and not is_generic_plan(skill_name, generated) and generation_state.owns(key, owner):
            # Replace a generic template that an older version stored for this skill
            for row in _stored_days(skill_name):
                db.session.delete(row)
            rows = [RoadmapTemplate(skill_name=normalize_skill_name(skill_name)[:100], **day) for day in generated]
            db.session.add_all(rows)
            db.session.commit()
            generation_state.succeed(key, owner)
            return RoadmapPlan(rows, "ai_generated")
        generation_state.fail(key, owner, "no AI plan", retry_after=gemini_client.retry_after())
    except Exception as e:
        db.session.rollback()
        generation_state.fail(key, owner, type(e).__name__)
        logging.warning(f"Roadmap generation for {skill_name} failed: {e}")
    return _fallback_plan(skill_name, num_days)


def _fallback_plan(skill_name, num_days):
    return RoadmapPlan([SimpleNamespace(**day) for day in get_fallback_roadmap(skill_name, num_days)], "fallback")


def generic_templates():
    """Skills whose stored plan is the built-in template (written before plans had an origin)."""
    by_skill = {}
    for row in RoadmapTemplate.query.order_by(RoadmapTemplate.skill_name, RoadmapTemplate.day_number).all():
        by_skill.setdefault(row.skill_name, []).append(row)
    return {skill: rows for skill, rows in by_skill.items() if is_generic_plan(skill, rows)}
