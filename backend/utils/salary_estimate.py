"""
How salary predictions are presented to students.

The model (ml/salary_model.py) is trained on a small table of undocumented origin, so
its output is only ever described as an ILLUSTRATIVE ESTIMATE. Every API response that
carries a salary figure uses build_salary_estimate(), so the range, the extrapolation
warning and the disclaimer always travel with the number.

One method everywhere: pass ALL the student's verified skills. The model's skill_count
describes a whole profile and the career is not one of its inputs, so counting only the
skills a career requires gave the same student different figures on different pages.
"""
import re

from ml.salary_model import DATA_DISCLAIMER, salary_predictor

EXTRAPOLATION_WARNING = ('Outside the range of the reference table (3 to 11 skills), '
                         'so this estimate is even less reliable.')

# Whole words only: a plain substring test for "earn" also matches "learn".
_QUESTION = re.compile(r'\b(salary|salaries|earn|earns|earning|earnings|lpa|ctc|money|pay|pays|paid|income|'
                       r'compensation|stipend)\b', re.I)
_ANSWER = re.compile(r'₹|\b(salary|salaries|lpa|ctc|compensation)\b', re.I)


def build_salary_estimate(skills, years_experience=0):
    """The model's prediction with everything needed to show it honestly."""
    res = salary_predictor.predict_salary(skills, years_experience)
    extrapolated = bool(res['extrapolated'])
    return {
        'estimated_lpa': res['estimated_lpa'],
        'range_min': res['range_min'],
        'range_max': res['range_max'],
        'is_estimate': True,
        'skill_count': len({s.lower().strip() for s in skills}),
        'extrapolated': extrapolated,
        'extrapolation_warning': EXTRAPOLATION_WARNING if extrapolated else None,
        'disclaimer': DATA_DISCLAIMER,
    }


def is_salary_question(text):
    return bool(_QUESTION.search(text or ''))


def mentions_salary(text):
    return bool(_ANSWER.search(text or ''))


def salary_sentence(estimate):
    """One consistent sentence for generated text (assistant answers and AI prompts)."""
    if not estimate:
        return 'A salary estimate is not available right now.'
    text = (f"SkillBridge's illustrative estimate for your verified skills is **₹{estimate['estimated_lpa']} LPA** "
            f"(illustrative range ₹{estimate['range_min']} to ₹{estimate['range_max']} LPA).")
    if estimate.get('extrapolation_warning'):
        text += f" {estimate['extrapolation_warning']}"
    return text


def salary_prompt_rules(estimate):
    """Rules for an AI model answering a question about salary."""
    return (f"SALARY RULES: {salary_sentence(estimate)} {DATA_DISCLAIMER} "
            "This is the only salary figure you may give, and you must call it an illustrative estimate. "
            "Never describe it as a market salary, an expected offer or a guarantee. Do not state other pay figures or "
            "a pay increase for learning a skill, and do not treat salaries in sample job descriptions as market data.")
