import os
import json
import logging
from utils.gemini_client import DEFAULT_MODELS, is_timeout, make_client
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)

client = None

def get_genai_client():
    global client
    if client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if api_key:
            client = make_client(api_key)
    return client


def generate_questions(skill_name, num_questions=5, avoid=None):
    """
    Generate MCQ questions using Google Gemini. `avoid` lists question texts that already
    exist, so the request is not spent on repeats.
    Returns:
        list of questions on success
        None on failure
    """

    known = [str(q).strip() for q in (avoid or []) if str(q).strip()][:30]
    avoid_block = ("\nDo NOT repeat or rephrase any of these existing questions:\n"
                   + "\n".join(f"- {q[:200]}" for q in known) + "\n") if known else ""

    prompt = f"""
Generate exactly {num_questions} multiple-choice questions for the skill "{skill_name}".

Rules:
- Test practical understanding of the skill, not trivia
- Exactly 4 distinct, plausible options; never "all of the above" or "none of the above"
- Exactly one correct answer; vary which letter is correct
- Mix the difficulty: about 30% Easy, 40% Medium, 30% Hard
{avoid_block}
Return ONLY valid JSON.

Example:

[
 {{
   "question":"...",
   "option_a":"...",
   "option_b":"...",
   "option_c":"...",
   "option_d":"...",
   "correct_answer":"A",
   "difficulty":"Easy"
 }}
]
"""

    ai_client = get_genai_client()
    if ai_client:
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
                questions = json.loads(text)

                if isinstance(questions, list) and len(questions) > 0:
                    logging.info(f"Generated {len(questions)} questions for {skill_name}")
                    return questions
            except Exception as e:
                logging.warning(f"Gemini Question Error with {model_name}: {e}")
                if is_timeout(e):
                    break  # a slow or unreachable API would time out again on the next model

    # Do NOT fall back to the generic templates: they are trivially answerable
    # (the sensible option is always correct), so storing them would let anyone
    # "verify" a skill. Callers must treat None as "questions unavailable".
    return None


def get_fallback_questions(skill_name, num_questions=5):
    """Provides standard fallback questions if Gemini API is unavailable or rate limited."""
    clean = skill_name.strip().title()
    templates = [
        {
            "question": f"What is the primary role of {clean} in modern software workflows?",
            "option_a": f"Developing applications, services, or solutions using {clean}",
            "option_b": "Replacing hardware and cooling systems",
            "option_c": "Serving static non-interactive styling exclusively",
            "option_d": "None of the above",
            "correct_answer": "A",
            "difficulty": "Easy"
        },
        {
            "question": f"Which of the following is considered a best practice when working with {clean}?",
            "option_a": "Writing modular, readable, and well-tested code",
            "option_b": "Skipping all error handling and logging",
            "option_c": "Hardcoding credentials and sensitive secrets",
            "option_d": "Avoiding documentation completely",
            "correct_answer": "A",
            "difficulty": "Easy"
        },
        {
            "question": f"When troubleshooting an issue in {clean}, what is the recommended first step?",
            "option_a": "Inspect logs and understand the stack trace or error message",
            "option_b": "Randomly delete dependencies and files",
            "option_c": "Reinstall the operating system",
            "option_d": "Ignore the problem",
            "correct_answer": "A",
            "difficulty": "Medium"
        },
        {
            "question": f"How does {clean} typically achieve reusability and maintainability?",
            "option_a": "Through modular functions, libraries, packages, or components",
            "option_b": "By copy-pasting code blocks repeatedly",
            "option_c": "By putting all code in a single unorganized script",
            "option_d": "Reusability is not supported",
            "correct_answer": "A",
            "difficulty": "Medium"
        },
        {
            "question": f"Which tool or practice is essential for collaborating effectively on {clean} projects?",
            "option_a": "Version control systems like Git alongside code reviews",
            "option_b": "Sharing zipped code over email without versioning",
            "option_c": "Directly modifying files on production servers",
            "option_d": "Avoiding version control completely",
            "correct_answer": "A",
            "difficulty": "Medium"
        }
    ]
    return templates[:num_questions]


def normalize_question_text(text):
    """Lowercase, strip whitespace/punctuation for duplicate comparison."""
    import re
    return re.sub(r'[^a-z0-9\s]', '', text.lower()).strip()