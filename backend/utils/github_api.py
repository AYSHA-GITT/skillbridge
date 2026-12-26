"""
GitHub practice projects for a skill (GitHub REST API, free).

Popular skills use a short reviewed list. For the others the search results are filtered
and ranked by relevance and quality, and cached for two weeks. Soft skills get no
repositories: there is nothing on GitHub to practise communication or leadership with.
"""
import logging
import math
import os
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import List, Optional

import requests

from utils import learning_resources as LR
from utils.skill_taxonomy import normalize_skill_name, skill_category

API = "https://api.github.com"
PROVIDER = "github"
CACHE_DAYS = 14
TIMEOUT_SECONDS = 6
DAILY_SEARCHES = 300
MAX_PROJECTS = 3
MIN_STARS = 20
MIN_README_BYTES = 400

# Reviewed on 2026-12-25: every link answers and matches its description.
CURATED_PROJECTS = {
    'python': [
        {'name': 'Python Mini Projects', 'description': 'Collection of beginner to intermediate Python hands-on projects.', 'url': 'https://github.com/Python-World/python-mini-projects'},
        {'name': 'PythonStdioGames', 'description': 'Text-based games in Python 3 that are short enough to read and rebuild.', 'url': 'https://github.com/asweigart/PythonStdioGames'}
    ],
    'machine learning': [
        {'name': 'ML From Scratch', 'description': 'Clean Python implementations of machine learning models.', 'url': 'https://github.com/eriklindernoren/ML-From-Scratch'},
        {'name': 'Hands-on Machine Learning', 'description': 'Notebooks demonstrating end-to-end ML workflows.', 'url': 'https://github.com/ageron/handson-ml3'}
    ],
    'react': [
        {'name': 'React Projects', 'description': 'React projects for practicing hooks, forms, context and routing.', 'url': 'https://github.com/john-smilga/react-projects'},
        {'name': 'Awesome React', 'description': 'Curated list of React tutorials, tools and example applications.', 'url': 'https://github.com/enaqx/awesome-react'}
    ],
    'sql': [
        {'name': 'SQL Murder Mystery', 'description': 'Interactive game designed to build SQL querying proficiency.', 'url': 'https://github.com/NUKnightLab/sql-mysteries'},
        {'name': 'Learn SQL', 'description': 'Exercises for beginners to learn SQL, with solutions.', 'url': 'https://github.com/WebDevSimplified/Learn-SQL'}
    ],
    'docker': [
        {'name': 'Docker Curriculum', 'description': 'A comprehensive tutorial on getting started with Docker.', 'url': 'https://github.com/prakhar1989/docker-curriculum'},
        {'name': 'Awesome Compose', 'description': 'Ready-to-run Docker Compose sample applications.', 'url': 'https://github.com/docker/awesome-compose'}
    ]
}

# GitHub topic of a skill when it is not simply the name with dashes
_TOPICS = {'node.js': 'nodejs', 'c++': 'cpp', 'c#': 'csharp', '.net': 'dotnet', 'ci/cd': 'ci-cd', 'power bi': 'powerbi',
           'vue': 'vuejs', 'next.js': 'nextjs', 'express': 'expressjs', 'go': 'golang', 'spark': 'apache-spark',
           'r': 'r', 'c': 'c', 'tailwind css': 'tailwindcss', 'gcp': 'google-cloud', 'statistics': 'statistics',
           'oop': 'object-oriented-programming', 'kafka': 'apache-kafka', 'airflow': 'apache-airflow'}
_LANGUAGES = {'python': 'Python', 'java': 'Java', 'javascript': 'JavaScript', 'typescript': 'TypeScript', 'c++': 'C++',
              'c#': 'C#', 'c': 'C', 'r': 'R', 'go': 'Go', 'kotlin': 'Kotlin', 'swift': 'Swift', 'php': 'PHP',
              'ruby': 'Ruby', 'rust': 'Rust', 'scala': 'Scala', 'matlab': 'MATLAB', 'bash': 'Shell', 'flask': 'Python',
              'django': 'Python', 'fastapi': 'Python', 'spring boot': 'Java', 'terraform': 'HCL'}
_NOTEBOOK_SKILLS = {'Data', 'ML/AI'}
_LEARNING = re.compile(r"\b(tutorials?|examples?|learn(?:ing)?|courses?|beginners?|projects?|exercises?|guides?|workshops?|"
                       r"samples?|hands-on|demos?|cookbook|starter|lessons?|practice|playground|boilerplate)\b", re.I)
_UNWANTED = re.compile(r"\b(torrents?|crack(?:ed|s)?|keygen|warez|cheats?|hacks?|proxy list|free followers|nsfw|"
                       r"dumps?|exam answers|assignment solutions?|casino|betting|leaked|license key)\b", re.I)

_OTHER_LANGUAGE = re.compile(r"[\u0400-\u04ff\u0600-\u06ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]"
                             r"|\b(?:curso|aprender|para|desde|programaci[oó]n|tutoriel|apprendre|lernen|und|"
                             r"em portugu[eê]s|en espa[nñ]ol|chinese|repositório|exercícios)\b", re.I)

_token_rejected = False


def _headers() -> dict:
    headers = {'User-Agent': 'SkillBridge-App', 'Accept': 'application/vnd.github+json'}
    token = (os.getenv('GITHUB_TOKEN') or '').strip()
    if token and token != 'your_github_token_here' and not _token_rejected:
        headers['Authorization'] = f'Bearer {token}'
    return headers


def _get(path: str, params: Optional[dict] = None) -> requests.Response:
    global _token_rejected
    LR.check_paused(PROVIDER)
    try:
        headers = _headers()
        res = requests.get(API + path, params=params, headers=headers, timeout=TIMEOUT_SECONDS)
        if res.status_code == 401 and 'Authorization' in headers:
            # An expired token must not disable the feature: public search works without one
            logging.warning("GITHUB_TOKEN was rejected; continuing without it (lower rate limit).")
            _token_rejected = True
            res = requests.get(API + path, params=params, headers=_headers(), timeout=TIMEOUT_SECONDS)
    except requests.RequestException as e:
        raise LR.pause(PROVIDER, 60, f"not reachable ({type(e).__name__})")
    if res.status_code in (403, 429):
        wait = res.headers.get('Retry-After')
        reset = res.headers.get('X-RateLimit-Reset')
        seconds = float(wait) if (wait or '').isdigit() else float(reset) - time.time() if (reset or '').isdigit() else 60
        raise LR.pause(PROVIDER, seconds, "rate limited")
    if res.status_code >= 500:
        raise LR.pause(PROVIDER, 60, f"HTTP {res.status_code}")
    return res


def _topic(skill: str) -> str:
    return _TOPICS.get(skill) or re.sub(r'[^a-z0-9]+', '-', skill).strip('-')


def _queries(skill: str) -> List[str]:
    quality = f"stars:>={MIN_STARS} archived:false"
    if skill == 'r':                            # one letter matches everything: rely on the language
        return [f'tutorial in:name,description,topics language:R {quality}', f'topic:r learn language:R {quality}']
    if skill == 'c':
        return [f'"c programming" in:name,description,topics language:C {quality}',
                f'"c language" learn in:name,description,topics language:C {quality}']
    return [f'topic:{_topic(skill)} tutorial {quality}', f'"{skill}" tutorial in:name,description {quality}']


def score_repository(repo: dict, skill: str) -> Optional[float]:
    """Relevance and quality of one repository, or None if it should not be recommended."""
    name, description = repo.get('name') or '', (repo.get('description') or '').strip()
    topics = [t.lower() for t in repo.get('topics') or []]
    stars = repo.get('stargazers_count') or 0
    text = f"{re.sub(r'[-_]', ' ', name)} . {description}"
    if repo.get('fork') or repo.get('archived') or repo.get('disabled') or repo.get('private') \
            or stars < MIN_STARS or len(description) < 15 or not repo.get('full_name'):
        return None
    if _UNWANTED.search(text) or any(_UNWANTED.search(t) for t in topics):
        return None
    if _OTHER_LANGUAGE.search(text) or 'cn' in re.split(r'[-_.]', name.lower()):
        return None                              # the material is not in English

    language, expected = repo.get('language'), _LANGUAGES.get(skill)
    in_name = LR.mentions_skill(re.sub(r'[-_]', ' ', name), skill)
    in_description = LR.mentions_skill(description, skill)
    in_topics = _topic(skill) in topics or skill.replace(' ', '-') in topics
    by_language = skill == 'r' and language == 'R'    # R is hardly used for anything but data work
    if not (in_name or in_description or by_language) and not (in_topics and len(topics) <= 8):
        return None                              # e.g. one of twenty tags on an unrelated project

    score = 3.0 * in_name + 2.0 * in_description + 1.5 * in_topics + 1.5 * by_language
    learning = f"{text} {' '.join(topics)}"
    if not _LEARNING.search(learning):
        return None
    score += 2.0 if _LEARNING.search(text) else 1.0
    if expected:
        score += 1.5 if language == expected else (0.0 if language in (None, 'Jupyter Notebook') else -1.0)
    elif skill_category(skill) in _NOTEBOOK_SKILLS and language == 'Jupyter Notebook':
        score += 0.5
    score += min(4.0, math.log10(stars + 1)) * 0.9
    score += 0.5 * bool(repo.get('license')) + 0.25 * bool(repo.get('homepage')) + 0.25 * (len(description) >= 40)
    try:
        pushed = datetime.fromisoformat((repo.get('pushed_at') or '').replace('Z', '+00:00'))
        years = (datetime.now(timezone.utc) - pushed).days / 365
        score += 1.0 if years < 1.5 else 0.0 if years < 4 else -1.5
    except ValueError:
        pass
    return score


def _has_documentation(full_name: str) -> bool:
    """Confirms that the link works and that the project explains itself."""
    res = _get(f'/repos/{full_name}/readme')
    return res.status_code == 200 and (res.json().get('size') or 0) >= MIN_README_BYTES


def _fetch(skill: str) -> List[dict]:
    ranked, seen = [], set()
    queries = _queries(skill)
    for _ in queries:
        LR.spend(PROVIDER, DAILY_SEARCHES)
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:          # no database access in there
        results = list(pool.map(lambda q: _get('/search/repositories', {'q': q, 'per_page': 30}), queries))
    for res in results:
        for repo in (res.json().get('items') or []) if res.status_code == 200 else []:
            key = (repo.get('full_name') or '').lower()
            score = None if key in seen else score_repository(repo, skill)
            seen.add(key)
            if score is not None:
                ranked.append((score, repo))
    ranked.sort(key=lambda r: r[0], reverse=True)
    candidates = [repo for _, repo in ranked[:3 * MAX_PROJECTS]]
    with ThreadPoolExecutor(max_workers=3 * MAX_PROJECTS) as pool:      # no database access in there
        documented = list(pool.map(_has_documentation, [repo['full_name'] for repo in candidates]))
    out, seen = [], set()
    for repo, has_docs in zip(candidates, documented):
        owner, name = repo['full_name'].lower().split('/')
        if not has_docs or owner in seen or name in seen:      # one project per author, no copies
            continue
        seen |= {owner, name}
        out.append({'name': repo['name'], 'description': repo['description'].strip()[:300],
                    'stars': repo['stargazers_count'], 'language': repo.get('language'),
                    'url': f"https://github.com/{repo['full_name']}"})
        if len(out) == MAX_PROJECTS:
            break
    return out


def search_github_projects(skill_name, max_results=2):
    """
    Practice repositories for a skill. If none can be recommended, one contextual search link
    for technical skills and nothing for soft skills.
    """
    skill = normalize_skill_name(skill_name)
    if not skill or LR.is_soft_skill(skill) or skill_category(skill) == 'Professional':
        return []
    if skill in CURATED_PROJECTS:
        return [dict(p) for p in CURATED_PROJECTS[skill][:max_results]]
    found = LR.cached_lookup(PROVIDER, skill, 'projects', lambda: _fetch(skill), CACHE_DAYS)
    if found.items:
        return found.items[:max_results]
    query = urllib.parse.quote(f"{LR.search_phrase(skill)} tutorial")
    return [{'name': f'Search GitHub for {skill}', 'description': f'Tutorial and example repositories for {skill}.',
             'url': f'https://github.com/search?type=repositories&q={query}', 'is_search_link': True}]
