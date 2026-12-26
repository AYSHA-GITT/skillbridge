import logging
import random

from extensions import db
from models import QuestionBank, QuizQuestionHistory
from utils import gemini_client, generation_state
from utils.ai_question_generator import generate_questions, normalize_question_text

MAXIMUM_QUESTIONS_PER_SKILL = 30   # the bank grows with real demand (retakes) up to this size
GENERATION_BATCH = 10              # questions asked for in one AI request
MIN_QUESTIONS_TO_VERIFY = 5   # a skill cannot be verified from fewer distinct questions

_WEAK_OPTION = {"all of the above", "none of the above", "both a and b", "all of these", "none of these"}


def validate_generated_question(item):
    """Reject malformed AI output before it can ever be stored. Returns a reason or None."""
    if not isinstance(item, dict):
        return "not an object"
    fields = ["question", "correct_answer", "difficulty"] + [f"option_{k}" for k in "abcd"]
    if any(item.get(f) is not None and not isinstance(item.get(f), str) for f in fields):
        return "field is not text"
    q = (item.get("question") or "").strip()
    if len(q) < 15:
        return "question too short"
    opts = [(item.get(f"option_{k}") or "").strip() for k in "abcd"]
    if len(q) > 500 or any(len(o) > 200 for o in opts):
        return "text too long"      # column sizes; PostgreSQL enforces them
    if any(not o for o in opts):
        return "missing option"
    if len({o.lower() for o in opts}) < 4:
        return "duplicate options"
    if any(o.lower().rstrip(".") in _WEAK_OPTION for o in opts):
        return "uses all/none-of-the-above"
    key = (item.get("correct_answer") or "").strip().upper()[:1]
    if key not in ("A", "B", "C", "D"):
        return "invalid answer key"
    if (item.get("difficulty") or "Medium").title() not in ("Easy", "Medium", "Hard"):
        return "invalid difficulty"
    return None


def _curated_for(skill_name=None):
    from data.curated_questions import CURATED_QUESTIONS
    if skill_name is None:
        return list(CURATED_QUESTIONS)
    key = (skill_name or "").strip().lower()
    return [q for q in CURATED_QUESTIONS if q["skill_name"] == key]


def seed_curated_questions(skill_name=None):
    """
    Insert the reviewed questions from data/curated_questions.py that are not
    in the bank yet (for one skill, or every curated skill). Idempotent: a
    question whose normalized text already exists for that skill is skipped,
    and every question is validated with the same rules as AI output.
    Returns the number of rows added.
    """
    items = _curated_for(skill_name)
    if not items:
        return 0
    skills = {q["skill_name"] for q in items}
    existing = {}
    for row in QuestionBank.query.filter(QuestionBank.skill_name.in_(skills)).all():
        existing.setdefault(row.skill_name, set()).add(normalize_question_text(row.question))
    added = 0
    for item in items:
        reason = validate_generated_question(item)
        if reason:
            logging.warning("Curated question rejected for %s: %s", item["skill_name"], reason)
            continue
        norm = normalize_question_text(item["question"])
        if norm in existing.setdefault(item["skill_name"], set()):
            continue
        db.session.add(QuestionBank(
            skill_name=item["skill_name"], question=item["question"].strip(),
            option_a=item["option_a"], option_b=item["option_b"],
            option_c=item["option_c"], option_d=item["option_d"],
            correct_answer=item["correct_answer"].upper()[:1],
            difficulty=item["difficulty"].title(),
        ))
        existing[item["skill_name"]].add(norm)
        added += 1
    if added:
        db.session.commit()
    return added


def curated_coverage():
    """Per-skill question counts in the bank (total / by difficulty) for every curated
    skill plus every skill a career requires - shows what can and cannot be verified."""
    from data.career_requirements import CAREER_REQUIREMENTS
    skills = {q["skill_name"] for q in _curated_for()}
    for req in CAREER_REQUIREMENTS.values():
        skills |= {s.lower() for s in req.get("required", [])}
    out = {}
    for skill in sorted(skills):
        rows = QuestionBank.query.filter_by(skill_name=skill).all()
        by_level = {}
        for r in rows:
            lvl = (r.difficulty or "Medium").title()
            by_level[lvl] = by_level.get(lvl, 0) + 1
        out[skill] = {"total": len(rows), "by_difficulty": by_level,
                      "verifiable": len(rows) >= MIN_QUESTIONS_TO_VERIFY}
    return out


def distinct_questions(rows):
    """Rows without repeated question texts (old imports stored some questions several times)."""
    seen, out = set(), []
    for q in rows:
        key = normalize_question_text(q.question or "")
        if key not in seen:
            seen.add(key)
            out.append(q)
    return out


def questions_for(skill_name):
    return distinct_questions(QuestionBank.query.filter_by(skill_name=skill_name).order_by(QuestionBank.id).all())


def answered_questions(student_id, rows):
    """The questions among `rows` this student has already answered (and seen the answers to)."""
    ids = {qid for (qid,) in db.session.query(QuizQuestionHistory.question_id).filter_by(student_id=student_id)}
    return [q for q in rows if q.id in ids]


def remember_answered(student_id, question_ids):
    """Best effort: a failure here must never lose the quiz result that was just saved."""
    try:
        known = {qid for (qid,) in db.session.query(QuizQuestionHistory.question_id)
                 .filter(QuizQuestionHistory.student_id == student_id,
                         QuizQuestionHistory.question_id.in_(list(question_ids)))}
        for qid in set(question_ids) - known:
            db.session.add(QuizQuestionHistory(student_id=student_id, question_id=qid))
        db.session.commit()
    except Exception as e:     # e.g. the same quiz submitted twice at the same moment
        db.session.rollback()
        logging.warning("Could not record answered questions: %s", e)


def select_quiz_questions(rows, count, answered_ids=()):
    """`count` questions with a balanced Easy/Medium/Hard mix, random within each level.
    Questions the student has not answered yet come first."""
    answered_ids = set(answered_ids)
    by_level = {}
    for q in rows:
        by_level.setdefault((q.difficulty or 'Medium').title(), []).append(q)
    levels = [lvl for lvl in ('Easy', 'Medium', 'Hard') if lvl in by_level] + \
             [lvl for lvl in by_level if lvl not in ('Easy', 'Medium', 'Hard')]
    for qs in by_level.values():
        random.shuffle(qs)
        qs.sort(key=lambda q: q.id not in answered_ids)     # taken from the end: new questions first
    selected, target = [], min(count, len(rows))
    while len(selected) < target:
        for lvl in levels:
            if by_level[lvl] and len(selected) < target:
                selected.append(by_level[lvl].pop())
    return selected


def _is_repeat(text, known_token_sets):
    """True for the same question with trivially different wording."""
    tokens = set(text.split())
    return any(len(tokens & other) / len(tokens | other) >= 0.85 for other in known_token_sets if tokens | other)


def generation_key(skill_name):
    return f"quiz:{(skill_name or '').strip().lower()}"[:200]


def ensure_minimum_questions(skill_name, needed=MIN_QUESTIONS_TO_VERIFY):
    """
    Make sure the bank holds `needed` distinct questions for the skill and return how many
    it holds. Stored questions are reused: curated ones are inserted first if missing, and
    the AI provider is asked only if there are still too few - by one request at a time,
    and not again until the cool-down after a failed attempt is over.
    """
    needed = max(MIN_QUESTIONS_TO_VERIFY, min(int(needed), MAXIMUM_QUESTIONS_PER_SKILL))
    current = questions_for(skill_name)
    if len(current) >= needed:
        return len(current)

    try:
        seed_curated_questions(skill_name)
    except Exception as e:  # curated data must never break quiz loading
        logging.warning("Could not seed curated questions for %s: %s", skill_name, e)
        db.session.rollback()
    current = questions_for(skill_name)
    if len(current) >= needed:
        return len(current)

    key = generation_key(skill_name)
    owner = generation_state.begin(key)
    if owner is None:
        # Someone else is generating (wait only if no quiz is possible yet), or cooling down
        if len(current) < MIN_QUESTIONS_TO_VERIFY:
            generation_state.wait_until_done(
                key, lambda: len(questions_for(skill_name)) >= MIN_QUESTIONS_TO_VERIFY)
        return len(questions_for(skill_name))

    try:
        current = questions_for(skill_name)       # the previous holder may have just finished
        if len(current) >= needed:
            generation_state.succeed(key, owner)
            return len(current)
        # One request costs the same quota for 5 or 10 questions, so always ask for a full batch
        batch = min(GENERATION_BATCH, MAXIMUM_QUESTIONS_PER_SKILL - len(current))
        avoid = [q.question for q in current]
        db.session.commit()                       # no open transaction during the slow call
        generated = generate_questions(skill_name, num_questions=batch, avoid=avoid)
        added = _store_generated(skill_name, generated or [], batch) \
            if generated and generation_state.owns(key, owner) else 0
        if added:
            generation_state.succeed(key, owner)
        else:
            generation_state.fail(key, owner, "no usable questions" if generated else "provider unavailable",
                                  retry_after=gemini_client.retry_after())
    except Exception as e:
        db.session.rollback()
        generation_state.fail(key, owner, type(e).__name__)
        logging.warning("Question generation for %s failed: %s", skill_name, e)
    return len(questions_for(skill_name))


def _store_generated(skill_name, generated, limit):
    known = {normalize_question_text(q.question) for q in QuestionBank.query.filter_by(skill_name=skill_name)}
    known_tokens = [set(k.split()) for k in known]
    added = 0
    for item in generated[:limit]:
        reason = validate_generated_question(item)
        if reason:
            logging.warning("Rejected generated question for %s: %s", skill_name, reason)
            continue
        text = item["question"].strip()
        normalized = normalize_question_text(text)
        if normalized in known or _is_repeat(normalized, known_tokens):
            continue
        db.session.add(QuestionBank(
            skill_name=skill_name,
            question=text,
            option_a=item["option_a"].strip(),
            option_b=item["option_b"].strip(),
            option_c=item["option_c"].strip(),
            option_d=item["option_d"].strip(),
            correct_answer=item["correct_answer"].strip().upper()[:1],
            difficulty=(item.get("difficulty") or "Medium").title()
        ))
        known.add(normalized)
        known_tokens.append(set(normalized.split()))
        added += 1
    db.session.commit()
    return added
