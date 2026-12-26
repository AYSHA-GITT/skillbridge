"""
Shared parts of the YouTube and GitHub recommendations: what a skill name means in a search,
the persistent result cache, and protection of the free API quotas.

Lookups are cached in the database and shared by every student (no personal data is stored
or sent). Each distinct lookup is made by one request at a time, within a daily budget, and
a provider that refuses or does not answer is left alone for a while.
"""
import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import ApiUsage, LearningResourceCache
from utils import generation_state
from utils.skill_taxonomy import find_skill_mentions, is_known_skill, normalize_skill_name

logger = logging.getLogger("skillbridge.resources")

CACHE_VERSION = "1"            # raise it when ranking changes, so old results are not reused
EMPTY_RESULT_DAYS = 3
WAIT_FOR_OTHER_SECONDS = 12.0


def enabled() -> bool:
    """LEARNING_RESOURCES_ENABLED=0 turns every live lookup off (tests, offline demos)."""
    return os.getenv("LEARNING_RESOURCES_ENABLED", "1").strip().lower() not in ("0", "false", "no")


# ── What a skill name means ──────────────────────────────────────────────

# Search phrase for names that are ambiguous or too short to search for by themselves
SEARCH_PHRASES: Dict[str, str] = {
    "r": "R programming for data science", "c": "C programming language", "go": "Golang programming",
    "c++": "C++ programming", "c#": "C# programming", ".net": ".NET development", "rust": "Rust programming language",
    "swift": "Swift iOS programming", "ruby": "Ruby programming", "scala": "Scala programming",
    "bash": "Bash shell scripting", "java": "Java programming", "python": "Python programming",
    "react": "React JS", "vue": "Vue.js", "angular": "Angular framework", "express": "Express.js Node",
    "flask": "Flask Python web framework", "django": "Django Python web framework",
    "redux": "Redux React state management", "bootstrap": "Bootstrap CSS framework",
    "spark": "Apache Spark PySpark", "kafka": "Apache Kafka", "airflow": "Apache Airflow", "hadoop": "Apache Hadoop",
    "excel": "Microsoft Excel", "tableau": "Tableau data visualization", "power bi": "Microsoft Power BI",
    "pandas": "Python pandas", "numpy": "Python NumPy", "seaborn": "Python seaborn", "matplotlib": "Python matplotlib",
    "statistics": "statistics for data science", "monitoring": "DevOps monitoring Prometheus Grafana",
    "testing": "software testing", "oop": "object oriented programming", "dbms": "database management systems DBMS",
    "oracle": "Oracle database SQL", "redis": "Redis database", "etl": "ETL data engineering",
    "nlp": "natural language processing NLP", "aws": "AWS cloud", "gcp": "Google Cloud Platform",
    "azure": "Microsoft Azure cloud", "agile": "Agile Scrum methodology", "git": "Git version control",
    "algorithms": "algorithms computer science", "networking": "computer networking",
    "communication": "professional communication skills", "teamwork": "teamwork skills workplace",
    "leadership": "leadership skills workplace", "problem solving": "problem solving skills",
}

# These names appear in ordinary text, so a mention only counts in these forms
AMBIGUOUS_MENTIONS: Dict[str, re.Pattern] = {
    "r": re.compile(r"\bR[- ]?(?:programming|language|studio|tutorials?|courses?|basics|markdown|scripts?|stats|statistics|packages?)\b"
                    r"|\b(?:in|using|with|learn|for) R\b(?!\s*&)|\bRStudio\b|\bggplot2?\b|\bdplyr\b|\btidyverse\b"
                    r"|\brstats\b|\br-programming\b|\br-language\b"),
    "c": re.compile(r"\bC[- ](?:programming|language|tutorials?|courses?|basics|programs?|pointers?)\b(?!\s*[+#])"
                    r"|\b(?:in|using|with|learn) C\b(?![+#])|\bc-programming\b|\bc-language\b"),
    "go": re.compile(r"\bgolang\b|\bgo[- ](?:programming|language|tutorial|course|lang)\b|\bgoroutines?\b", re.I),
    "excel": re.compile(r"\bexcel\b(?!\s+(?:in|at|academy)\b)", re.I),
}

_SOFT_SKILLS = {
    "communication", "teamwork", "leadership", "problem solving", "presentation", "public speaking",
    "time management", "critical thinking", "negotiation", "creativity", "adaptability", "collaboration",
    "stakeholder management", "emotional intelligence", "interpersonal", "conflict resolution", "mentoring",
    "customer service", "business writing", "decision making", "work ethic", "attention to detail",
}

_STOP = set("a an and the of to for in on with your from using how what is are be by at or vs its into day days part "
            "tutorial tutorials beginner beginners basics basic introduction intro explained explain guide course full "
            "crash step simple simply learn learning video youtube project mini hands complete visual visually "
            "first key concepts practical exercises setup fundamentals skill validation working real world".split())


def is_soft_skill(skill: str) -> bool:
    name = re.sub(r"\s+skills?$", "", normalize_skill_name(skill))
    return name in _SOFT_SKILLS


def search_phrase(skill: str) -> str:
    name = normalize_skill_name(skill)
    if name in SEARCH_PHRASES:
        return SEARCH_PHRASES[name]
    return f"{name} skills workplace" if is_soft_skill(name) else name


def mentions_skill(text: str, skill: str) -> bool:
    """True if the text is about this skill, not merely containing the same letters."""
    name = normalize_skill_name(skill)
    if name in AMBIGUOUS_MENTIONS:
        return bool(AMBIGUOUS_MENTIONS[name].search(text))
    if is_known_skill(name) and name in find_skill_mentions(text):
        return True
    words = re.escape(name).replace(r"\ ", r"[\s-]+").replace("/", r"[/\s-]?")
    return bool(re.search(rf"(?<![A-Za-z0-9]){words}s?(?![A-Za-z0-9+#])", text, re.I))


def topic_words(text: str, skill: str) -> set:
    """Meaningful words of a roadmap topic, without the skill's own name."""
    own = set(re.findall(r"[a-z0-9+#]+", f"{skill} {search_phrase(skill)}".lower()))
    words = {w for w in re.findall(r"[a-z0-9+#]+", (text or "").lower()) if len(w) > 1}
    return words - own - _STOP


# ── Quota protection ─────────────────────────────────────────────────────

class ProviderUnavailable(RuntimeError):
    def __init__(self, reason: str, retry_after: float = 60):
        super().__init__(reason)
        self.reason, self.retry_after = reason, retry_after


_lock = threading.Lock()
_paused: Dict[str, Tuple[float, str]] = {}


def pause(provider: str, seconds: float, reason: str) -> ProviderUnavailable:
    """Stop calling a provider for a while (at most an hour, then it is checked again)."""
    seconds = max(1.0, min(float(seconds), 3600.0))
    with _lock:
        _paused[provider] = (time.monotonic() + seconds, reason)
    logger.warning("%s lookups paused for %ds: %s", provider, seconds, reason)
    return ProviderUnavailable(reason, seconds)


def check_paused(provider: str) -> None:
    with _lock:
        entry = _paused.get(provider)
    if entry and entry[0] > time.monotonic():
        raise ProviderUnavailable(entry[1], entry[0] - time.monotonic())


def reset_pauses() -> None:
    with _lock:
        _paused.clear()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def spend(provider: str, limit: int, utc_offset_hours: int = 0) -> None:
    """Count one request against today's budget; raises when the budget is used up."""
    day = (_utcnow() + timedelta(hours=utc_offset_hours)).strftime("%Y-%m-%d")
    if db.session.get(ApiUsage, (provider, day)) is None:
        try:
            db.session.add(ApiUsage(provider=provider, day=day, calls=0))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
    done = db.session.execute(update(ApiUsage)
                              .where(ApiUsage.provider == provider, ApiUsage.day == day, ApiUsage.calls < limit)
                              .values(calls=ApiUsage.calls + 1)
                              .execution_options(synchronize_session=False))
    db.session.commit()
    if done.rowcount != 1:
        raise pause(provider, 3600, "daily budget used up")


# ── Cache ────────────────────────────────────────────────────────────────

class Lookup:
    """Result of a cached lookup. status: ok | empty | unavailable | limited"""

    def __init__(self, items: List[dict], status: str, cached: bool = False, retry_after: int = 0):
        self.items, self.status, self.cached, self.retry_after = items, status, cached, retry_after


def _read(key: str) -> Optional[Lookup]:
    row = db.session.get(LearningResourceCache, key, populate_existing=True)
    if not row or row.expires_at <= _utcnow():
        return None
    try:
        items = json.loads(row.payload)
    except ValueError:
        return None
    return Lookup(items, "ok" if items else "empty", cached=True)


def _write(key: str, provider: str, skill: str, query: str, items: List[dict], days: int) -> None:
    now = _utcnow()
    LearningResourceCache.query.filter(LearningResourceCache.expires_at <= now).delete(synchronize_session=False)
    db.session.merge(LearningResourceCache(
        key=key, provider=provider, skill_name=skill[:100], search_text=query[:300], payload=json.dumps(items),
        fetched_at=now, expires_at=now + timedelta(days=days if items else EMPTY_RESULT_DAYS)))
    db.session.commit()


def cached_lookup(provider: str, skill: str, query: str, fetch: Callable[[], List[dict]], ttl_days: int,
                  allow_fetch: Callable[[], bool] = lambda: True) -> Lookup:
    """Cached result, or fetch() by one request at a time. Never raises for provider problems.
    Commits the session: call it before making other changes in a request."""
    raw = "|".join((CACHE_VERSION, provider, skill, " ".join(query.lower().split())))
    key = f"{provider}:{hashlib.sha256(raw.encode()).hexdigest()[:40]}"
    hit = _read(key)
    if hit:
        return hit
    if not enabled():
        return Lookup([], "unavailable")
    try:
        check_paused(provider)
    except ProviderUnavailable as e:
        return Lookup([], "unavailable", retry_after=int(e.retry_after))
    if generation_state.seconds_until_retry(key):
        return Lookup([], "unavailable", retry_after=generation_state.seconds_until_retry(key))
    if not allow_fetch():
        return Lookup([], "limited")

    owner = generation_state.begin(key, lease_seconds=60)
    if owner is None:
        generation_state.wait_until_done(key, timeout=WAIT_FOR_OTHER_SECONDS)
        return _read(key) or Lookup([], "unavailable", retry_after=generation_state.seconds_until_retry(key))
    try:
        hit = _read(key)                 # the previous holder may have just finished
        if not hit:
            items = fetch()
            _write(key, provider, skill, query, items, ttl_days)
            hit = Lookup(items, "ok" if items else "empty")
        generation_state.succeed(key, owner)
        return hit
    except ProviderUnavailable as e:
        generation_state.fail(key, owner, e.reason, e.retry_after)
    except Exception as e:
        db.session.rollback()
        logger.warning("%s lookup failed: %s", provider, type(e).__name__)
        generation_state.fail(key, owner, type(e).__name__)
    return Lookup([], "unavailable", retry_after=generation_state.seconds_until_retry(key))
