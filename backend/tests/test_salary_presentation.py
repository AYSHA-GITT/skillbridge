"""Salary figures are always presented as illustrative estimates (2026-12-26)."""
import unittest
from unittest import mock

from tests.base import app, reset_db, make_student, login  # must be first

from ml.salary_model import DATA_DISCLAIMER, salary_predictor
from utils import career_assistant
from utils.salary_estimate import (
    EXTRAPOLATION_WARNING, build_salary_estimate, is_salary_question, salary_sentence,
)

BASE = '/api/student'
SKILLS = ['python', 'sql', 'git', 'flask']


class SalaryPresentationTests(unittest.TestCase):
    def setUp(self):
        reset_db()
        with app.app_context():
            make_student('sal@test.com')
        self.c = app.test_client()
        login(self.c, 'sal@test.com')

    def as_verified(self, skills):
        return mock.patch('routes.student.verified_skill_names', return_value=list(skills))

    def check(self, est):
        self.assertTrue(est['is_estimate'])
        self.assertEqual(est['disclaimer'], DATA_DISCLAIMER)
        self.assertLess(est['range_min'], est['estimated_lpa'])
        self.assertGreater(est['range_max'], est['estimated_lpa'])
        self.assertEqual(est['extrapolation_warning'], EXTRAPOLATION_WARNING if est['extrapolated'] else None)

    def test_numbers_are_the_models_own(self):
        for skills in ([], ['python'], SKILLS, [f's{i}' for i in range(20)]):
            est, raw = build_salary_estimate(skills), salary_predictor.predict_salary(skills)
            for key in ('estimated_lpa', 'range_min', 'range_max', 'extrapolated', 'disclaimer'):
                self.assertEqual(est[key], raw[key])

    def test_extrapolation_boundaries(self):
        flags = {n: build_salary_estimate([f's{i}' for i in range(n)])['extrapolated'] for n in (2, 3, 11, 12)}
        self.assertEqual(flags, {2: True, 3: False, 11: False, 12: True})

    def test_simulator_returns_range_and_warning_for_both_figures(self):
        with self.as_verified(['python', 'sql']):
            body = self.c.post(f'{BASE}/simulate_salary', json={'additional_skills': ['docker', 'aws']}).get_json()
        self.check(body['current_estimate'])
        self.check(body['projected_estimate'])
        self.assertTrue(body['current_estimate']['extrapolated'])
        self.assertFalse(body['projected_estimate']['extrapolated'])
        # existing fields are kept and agree
        self.assertEqual(body['current_salary'], body['current_estimate']['estimated_lpa'])
        self.assertEqual(body['projected_salary'], body['projected_estimate']['estimated_lpa'])

    def test_every_career_endpoint_sends_the_disclaimer(self):
        with self.as_verified(SKILLS):
            recs = self.c.get(f'{BASE}/career_recommendations').get_json()
            one = self.c.get(f'{BASE}/career_recommendation/data analyst').get_json()
            comp = self.c.post(f'{BASE}/compare_careers', json={'careers': ['data analyst', 'data scientist']}).get_json()
            insights = self.c.get(f'{BASE}/career_insights').get_json()
        items = recs['recommendations'] + [recs['top_recommendation'], one] + comp['comparison'] + insights['careers']
        self.assertGreater(len(items), 10)
        for item in items:
            self.check(item['salary_estimate'])
            self.assertEqual(item['estimated_salary_lpa'], item['salary_estimate']['estimated_lpa'])

    def test_same_student_gets_the_same_estimate_everywhere(self):
        # pandas is only nice-to-have for a data analyst: it used to be left out of the
        # dashboard and career figures (5.6) but counted by the simulator and assistant (6.58)
        skills = ['python', 'sql', 'excel', 'statistics', 'pandas']
        expected = build_salary_estimate(skills)
        self.assertEqual(expected['skill_count'], 5)
        with self.as_verified(skills):
            recs = self.c.get(f'{BASE}/career_recommendations').get_json()
            comp = self.c.post(f'{BASE}/compare_careers', json={'careers': ['data analyst', 'web developer']}).get_json()
            insights = self.c.get(f'{BASE}/career_insights').get_json()
            sim = self.c.post(f'{BASE}/simulate_salary', json={'additional_skills': ['docker']}).get_json()
        seen = [sim['current_estimate'], self.ask('What salary?', skills=skills)['salary_estimate']]
        seen += [x['salary_estimate'] for x in recs['recommendations'] + comp['comparison'] + insights['careers']]
        for est in seen:
            self.assertEqual(est, expected)
        self.assertEqual(sim['projected_estimate']['skill_count'], 6)

    def test_skill_count_ignores_case_and_duplicates(self):
        self.assertEqual(build_salary_estimate(['Python', 'python ', 'SQL'])['skill_count'], 2)

    # ── Assistant ───────────────────────────────────────────────────────
    def ask(self, question, text='', provider='None Available', skills=SKILLS):
        self.prompts = []

        def generate(prompt, system_instruction=None):
            self.prompts.append(prompt)
            return {'text': text, 'provider': provider, 'model': 'm'}
        with self.as_verified(skills), \
                mock.patch('utils.ai_providers.ai_provider_manager.generate_with_fallback', side_effect=generate):
            res = self.c.post(f'{BASE}/ask_assistant', json={'question': question})
        self.assertEqual(res.status_code, 200)
        return res.get_json()

    def test_assistant_without_ai_calls_it_an_illustrative_estimate(self):
        body = self.ask('How can I improve my salary?')
        self.check(body['salary_estimate'])
        self.assertIn('illustrative estimate', body['answer'])
        self.assertIn('not a market salary', body['answer'])
        self.assertIn(f"₹{body['salary_estimate']['estimated_lpa']} LPA", body['answer'])
        for wrong in ('market compensation', 'qualifies you', '1.5', 'high-demand'):
            self.assertNotIn(wrong, body['answer'])

    def test_assistant_answer_carries_the_extrapolation_warning(self):
        body = self.ask('What salary can I get?', skills=['python'])
        self.assertTrue(body['salary_estimate']['extrapolated'])
        self.assertIn(EXTRAPOLATION_WARNING, body['answer'])

    def test_ai_answer_gets_the_rules_and_the_estimate(self):
        body = self.ask('How can I improve my salary for data analyst roles with SQL and Python?',
                        text='You could earn more.', provider='Gemini')
        self.check(body['salary_estimate'])
        if self.prompts:  # retrieval found documents, so the AI model was asked
            self.assertIn('SALARY RULES', self.prompts[0])
            self.assertIn('illustrative estimate', self.prompts[0])
            self.assertEqual(body['answer'], 'You could earn more.')

    def test_estimate_is_attached_when_only_the_answer_mentions_pay(self):
        body = self.ask('Which skills does a data analyst need?', text='SQL. Salaries vary.', provider='Gemini')
        self.assertIn('salary_estimate', body)

    def test_learning_questions_are_not_salary_questions(self):
        for q in ('How do I learn docker?', 'payload format', 'machine learning'):
            self.assertFalse(is_salary_question(q), q)
        for q in ('How much can I earn?', 'expected LPA', 'Is the pay good?', 'CTC for freshers'):
            self.assertTrue(is_salary_question(q), q)
        body = self.ask('Which skills does a data analyst need to learn?', text='SQL and Excel.', provider='Gemini')
        self.assertNotIn('salary_estimate', body)

    def test_missing_estimate_is_not_replaced_by_a_number(self):
        self.assertEqual(salary_sentence(None), 'A salary estimate is not available right now.')
        answer = career_assistant.generate_fallback_answer({}, 'What salary?')
        self.assertIn('not available', answer)
        self.assertNotIn('₹', answer)


if __name__ == '__main__':
    unittest.main()
