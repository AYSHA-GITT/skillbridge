"""
YouTube video recommendations (YouTube Data API v3, free quota).

One lookup costs about 101 of the 10,000 free units per day: one search (100) plus one
details request (1) that confirms the videos are public and gives their length and views.
Results are filtered and ranked for the skill, topic and level, then cached for 30 days,
the longest period the YouTube API terms allow.
"""
import html
import math
import os
import re
import urllib.parse
from typing import Callable, Dict, List, Optional

import requests

from utils import learning_resources as LR
from utils.skill_taxonomy import find_skill_mentions, normalize_skill_name

API = "https://www.googleapis.com/youtube/v3"
PROVIDER = "youtube"
CACHE_DAYS = 30
TIMEOUT_SECONDS = 6
PACIFIC_OFFSET_HOURS = -8        # the quota resets at midnight Pacific time
MIN_SECONDS = 120                # leaves out Shorts
MAX_VIDEOS = 3

_TEACHING = re.compile(
    r"\b(tutorials?|courses?|learn|explained|explanation|beginners?|crash|guide|how to|introduction|intro|basics|"
    r"lectures?|lessons?|projects?|programming|training|fundamentals|walkthrough|masterclass|bootcamp|"
    r"for data science|step by step|examples?|tips|in \d+ (?:min|minutes|hours?))\b", re.I)
_UNRELATED = re.compile(
    r"\b(news|lyrics?|songs?|music video|kids|nursery|alphabets?|phonics|cartoon|movie|trailer|prank|vlog|gameplay|"
    r"reaction|asmr|unboxing|whatsapp status|motivation(?:al)?|handwriting|letter [a-z]\b|"
    r"ssc|cgl|chsl|upsc|pyqs?|bank exam|current affairs|horoscope|recipe)\b|#shorts?\b", re.I)
_ADVANCED = re.compile(r"\b(advanced|expert|deep dive|internals|senior)\b", re.I)
_BEGINNER = re.compile(r"\b(beginners?|basics|introduction|intro|crash course|from scratch|zero to|fundamentals|first)\b", re.I)


def _key() -> str:
    key = (os.getenv("YOUTUBE_API_KEY") or "").strip()
    return "" if key == "your_youtube_api_key_here" else key


def _daily_limit() -> int:
    try:
        return max(0, int(os.getenv("YOUTUBE_DAILY_SEARCHES", "90")))
    except ValueError:
        return 90


def search_url(query: str) -> str:
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)


def build_query(skill: str, topic: str = "", hint: str = "", level: str = "beginner") -> str:
    """A search phrase that says which subject is meant: "R programming for data science
    dplyr tutorial", not "R"."""
    phrase = LR.search_phrase(skill)
    # the plan's search hint is written as a search phrase; the topic is a heading
    detail = re.sub(r"^[A-Za-z0-9 ]{2,20}:\s*", "", (hint or "").strip()) or (topic or "").strip()
    seen = set(re.findall(r"[a-z0-9+#.]+", phrase.lower())) | {normalize_skill_name(skill)}
    extra = [w for w in detail.split() if re.sub(r"[^a-z0-9+#.]", "", w.lower()) not in seen]
    query = " ".join([phrase] + extra)
    if not re.search(r"\b(tutorial|course|explained|guide|project)", query, re.I):
        query += " tutorial"
    if level == "beginner" and "beginner" not in query.lower():
        query += " for beginners"
    return query[:150]


def _get(path: str, params: dict) -> dict:
    LR.check_paused(PROVIDER)
    try:
        # the key goes in a header, so it cannot appear in logged URLs or exceptions
        res = requests.get(f"{API}/{path}", params=params, headers={"X-Goog-Api-Key": _key()}, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as e:
        raise LR.pause(PROVIDER, 60, f"not reachable ({type(e).__name__})")
    if res.status_code == 200:
        try:
            return res.json()
        except ValueError:
            raise LR.ProviderUnavailable("unreadable answer")
    try:
        reason = (res.json()["error"].get("errors") or [{}])[0].get("reason", "")
    except Exception:
        reason = ""
    if reason in ("quotaExceeded", "dailyLimitExceeded"):
        raise LR.pause(PROVIDER, 3600, "daily quota used up")
    if res.status_code == 429 or reason in ("rateLimitExceeded", "userRateLimitExceeded"):
        raise LR.pause(PROVIDER, 120, "rate limited")
    if res.status_code in (400, 401, 403):
        raise LR.pause(PROVIDER, 600, f"request refused ({reason or res.status_code})")
    raise LR.pause(PROVIDER, 60, f"HTTP {res.status_code}")


def _seconds(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def _length(seconds: int) -> str:
    h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def score_video(video: dict, skill: str, topic: str, level: str) -> Optional[float]:
    """Relevance of one video, or None if it should not be recommended."""
    sn, title = video.get("snippet") or {}, html.unescape((video.get("snippet") or {}).get("title") or "")
    description = html.unescape(sn.get("description") or "")[:1200]
    seconds = _seconds((video.get("contentDetails") or {}).get("duration", ""))
    status = video.get("status") or {}
    if status.get("privacyStatus") != "public" or status.get("uploadStatus", "processed") != "processed" \
            or sn.get("liveBroadcastContent", "none") != "none" or seconds < MIN_SECONDS:
        return None
    if _UNRELATED.search(title) or not _TEACHING.search(f"{title} {description[:300]}"):
        return None

    words = LR.topic_words(topic, skill)
    title_words = set(re.findall(r"[a-z0-9+#]+", title.lower()))
    in_title = len(words & title_words) / len(words) if words else 0.0
    skill_in_title = LR.mentions_skill(title, skill)
    # a topic can be about a related tool, e.g. "Docker basics" on a Kubernetes plan
    related_in_title = bool(set(find_skill_mentions(topic)) & set(find_skill_mentions(title)))
    if not skill_in_title and not related_in_title \
            and not (LR.mentions_skill(description, skill) and in_title >= 0.5):
        return None

    in_text = len(words & set(re.findall(r"[a-z0-9+#]+", description.lower()))) / len(words) if words else 0.0
    score = (3.0 if skill_in_title else 1.0) + 4.0 * in_title + 1.0 * in_text
    try:
        views = int((video.get("statistics") or {}).get("viewCount", 0))
    except (TypeError, ValueError):
        views = 0
    score += 0.4 * min(7.0, math.log10(views + 1))
    language = (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").lower()[:2]
    score += {"": 0.0, "en": 0.5, "hi": 0.0}.get(language, -3.0)
    if level == "beginner":
        score += (1.0 if _BEGINNER.search(title) else 0.0) - (2.0 if _ADVANCED.search(title) else 0.0)
    elif _ADVANCED.search(title) or re.search(r"\bprojects?\b|\bintermediate\b", title, re.I):
        score += 0.5
    if seconds > 6 * 3600:
        score -= 0.5
    return score


def _fetch(skill: str, topic: str, query: str, level: str) -> List[dict]:
    LR.check_paused(PROVIDER)
    LR.spend(PROVIDER, _daily_limit(), PACIFIC_OFFSET_HOURS)
    found = _get("search", {"part": "snippet", "type": "video", "maxResults": 20, "q": query,
                            "relevanceLanguage": "en", "safeSearch": "strict"}).get("items") or []
    ids = [i["id"]["videoId"] for i in found if re.fullmatch(r"[\w-]{11}", (i.get("id") or {}).get("videoId") or "")]
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    details = _get("videos", {"part": "snippet,contentDetails,status,statistics", "id": ",".join(ids)}).get("items") or []
    ranked = []
    for video in details:
        score = score_video(video, skill, topic, level)
        if score is not None and video.get("id") in ids:
            ranked.append((score, -ids.index(video["id"]), video))
    ranked.sort(key=lambda r: r[:2], reverse=True)

    out, titles = [], set()
    for score, _, video in ranked:
        sn, vid = video["snippet"], video["id"]
        title = html.unescape(sn["title"]).strip()
        if title.lower() in titles:            # the same video uploaded twice
            continue
        titles.add(title.lower())
        out.append({"video_id": vid, "title": title, "channel": html.unescape(sn.get("channelTitle") or "YouTube"),
                    "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "duration": _length(_seconds(video["contentDetails"]["duration"]))})
        if len(out) == MAX_VIDEOS:
            break
    return out


def recommend_videos(skill: str, topic: str = "", hint: str = "", level: str = "beginner",
                     allow_fetch: Callable[[], bool] = lambda: True) -> Dict:
    """Videos for a skill or for one roadmap topic, always with a search link as a fallback."""
    name = normalize_skill_name(skill)
    query = build_query(name, topic, hint, level)
    if not _key():
        result = LR.Lookup([], "unavailable")
    else:
        # topic and hint are ranking input too, but both are already part of the query
        subject = f"{topic} {hint}".strip()
        result = LR.cached_lookup(PROVIDER, name, f"{query}|{level}|{subject}",
                                  lambda: _fetch(name, subject, query, level), CACHE_DAYS, allow_fetch)
    return {"videos": result.items, "status": result.status, "cached": result.cached,
            "retry_after_seconds": result.retry_after, "search_url": search_url(query)}


def search_youtube_videos(query, max_results=3):
    """Videos for a skill name; a single search link if none can be recommended."""
    found = recommend_videos(query)
    if found["videos"]:
        return found["videos"][:max_results]
    return [{"title": f"Search YouTube for {query}", "url": found["search_url"], "channel": "YouTube Search",
             "thumbnail": "", "is_search_link": True}]
