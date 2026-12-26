"""
Achievement badges: which are unlocked, their progress and the date shown.

Accounts created before the creation date was recorded have students.created_at = NULL.
Those students must still get their badges, without a made-up date.
"""
from tests.base import app, db, reset_db, make_student, login  # must be first

import unittest
from datetime import datetime
from unittest import mock

from sqlalchemy import text

from models import Resume, Skill, SkillVerification, StudyPlan, Student

BADGE_IDS = ['resume_uploaded', 'first_quiz', 'three_skills', 'high_performer', 'roadmap_starter',
             'career_ready', 'fl_contributor']


class BadgesTest(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.sid = make_student('badges@test.com', created_at=datetime(2026, 3, 9, 23, 30))
        self.client = app.test_client()
        login(self.client, 'badges@test.com')

    def add_activity(self, resumes=0, quiz_scores=(), completed_days=0, readiness=0.0):
        with app.app_context():
            db.session.get(Student, self.sid).readiness_score = readiness
            for n in range(resumes):
                db.session.add(Resume(student_id=self.sid, file_path=f'r{n}.pdf', original_filename=f'r{n}.pdf'))
            for n, score in enumerate(quiz_scores):
                skill = Skill(student_id=self.sid, skill_name=f'skill-{n}', source='self_declared')
                db.session.add(skill)
                db.session.flush()
                db.session.add(SkillVerification(student_id=self.sid, skill_id=skill.id, quiz_question_count=10,
                                                 quiz_correct_count=int(score // 10), quiz_score_percent=score,
                                                 verification_score=score / 100))
            for n in range(completed_days):
                db.session.add(StudyPlan(student_id=self.sid, skill_name='sql', day_number=n + 1, topic='t',
                                         is_completed=True))
            db.session.commit()

    def clear_created_at(self):
        with app.app_context():
            db.session.execute(text('UPDATE students SET created_at = NULL WHERE id = :id'), {'id': self.sid})
            db.session.commit()

    def badges(self, client=None):
        res = (client or self.client).get('/api/student/badges')
        self.assertEqual(res.status_code, 200)
        rows = res.get_json()['badges']
        self.assertEqual([b['id'] for b in rows], BADGE_IDS)
        return {b['id']: b for b in rows}

    def summary(self):
        return {k: (b['unlocked'], b['progress'], b['unlocked_at']) for k, b in self.badges().items()}

    def test_valid_creation_date_is_shown(self):
        self.add_activity(resumes=1)
        badge = self.badges()['resume_uploaded']
        self.assertEqual((badge['unlocked'], badge['progress'], badge['unlocked_at']), (True, 100, '2026-03-09'))

    def test_null_creation_date_keeps_the_badge_without_inventing_a_date(self):
        self.add_activity(resumes=1)
        before = self.summary()
        self.clear_created_at()
        after = self.summary()
        self.assertEqual(after['resume_uploaded'], (True, 100, None))
        self.assertEqual({k: v for k, v in after.items() if k != 'resume_uploaded'},
                         {k: v for k, v in before.items() if k != 'resume_uploaded'})
        with app.app_context():
            self.assertIsNone(db.session.get(Student, self.sid).created_at)   # nothing written back

    def test_row_inserted_without_a_creation_date(self):
        """An older script or import that never mentions the column."""
        with app.app_context():
            db.session.execute(text(
                "INSERT INTO students (name, email, password_hash, role, is_active) "
                "SELECT 'Old Import', 'old@test.com', password_hash, 'student', is_active FROM students WHERE id = :id"),
                {'id': self.sid})
            self.sid = db.session.execute(text("SELECT id FROM students WHERE email = 'old@test.com'")).scalar()
            db.session.commit()
        self.add_activity(resumes=1)
        client = app.test_client()
        login(client, 'old@test.com')
        badge = self.badges(client)['resume_uploaded']
        self.assertEqual((badge['unlocked'], badge['unlocked_at']), (True, None))

    def test_student_with_no_badges(self):
        nothing = {k: (False, 0, None) for k in BADGE_IDS}
        self.assertEqual(self.summary(), nothing)
        self.clear_created_at()
        self.assertEqual(self.summary(), nothing)

    def test_student_with_every_badge(self):
        self.add_activity(resumes=2, quiz_scores=(80.0, 75.0, 70.0), completed_days=3, readiness=75.0)
        expected = {k: (True, 100, 'Recently') for k in BADGE_IDS}
        expected['resume_uploaded'] = (True, 100, '2026-03-09')
        self.assertEqual(self.summary(), expected)
        self.clear_created_at()
        expected['resume_uploaded'] = (True, 100, None)
        self.assertEqual(self.summary(), expected)

    def test_partial_progress_just_below_each_limit(self):
        self.add_activity(quiz_scores=(79.9, 70.0, 69.0), completed_days=2, readiness=74.9)
        self.assertEqual(self.summary(), {
            'resume_uploaded': (False, 0, None),
            'first_quiz': (True, 100, 'Recently'),
            'three_skills': (False, 66, None),        # 69% is below the 70% pass mark
            'high_performer': (False, 0, None),       # 79.9% is below 80%
            'roadmap_starter': (False, 66, None),
            'career_ready': (False, 99, None),
            'fl_contributor': (True, 100, 'Recently'),
        })

    def test_unrelated_errors_are_not_hidden(self):
        with mock.patch('utils.skill_passport.verified_skill_names', side_effect=RuntimeError('real problem')):
            with self.assertRaisesRegex(RuntimeError, 'real problem'):
                self.client.get('/api/student/badges')


if __name__ == '__main__':
    unittest.main()
