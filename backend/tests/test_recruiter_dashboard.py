"""
Recruiter dashboard: hiring insights, recent activity and recommended candidates are real,
limited to the recruiter's own organisation, and follow the student's consent.
"""
from tests.base import app, db, login  # must be first

import json
import unittest

from models import JobListing, Skill, SkillVerification, SkillVerificationRequest, Student
from tests.test_recruiter_portal import RecruiterBase, _api


class DashboardBase(RecruiterBase):
    def dash(self, client=None):
        res, body = _api(client or self.rec, 'get', '/api/recruiter/dashboard')
        self.assertEqual(res.status_code, 200, body)
        return body

    def recs(self, client=None):
        res, body = _api(client or self.rec, 'get', '/api/recruiter/dashboard/recommendations')
        self.assertEqual(res.status_code, 200, body)
        return body

    def visible(self, client=None, on=True, skill_filter='all', sections=None):
        res, body = _api(client or self.stu, 'put', '/api/candidate/discovery', json={
            'is_discoverable': on, 'consent': True,
            'visibility': {'sections': sections or {'profile': True, 'skills': True}, 'skill_filter': skill_filter}})
        self.assertEqual(res.status_code, 200, body)

    def activity(self, kind, client=None):
        return [a for a in self.dash(client)['activity'] if a['type'] == kind]

    def shortlist(self, name='Data team'):
        sl = _api(self.rec, 'post', '/api/recruiter/shortlists', json={'name': name})[1]['shortlist']
        res, body = _api(self.rec, 'post', f"/api/recruiter/shortlists/{sl['id']}/entries",
                         json={'candidate_ref': self.ref()})
        self.assertEqual(res.status_code, 201, body)

    def ask(self, skill='sql'):
        res, body = _api(self.rec, 'post', f'/api/recruiter/candidates/{self.ref()}/verification_requests',
                         json={'skills': [skill]})
        self.assertEqual(res.status_code, 201, body)
        return body['requests'][0]['id']


class InsightsTests(DashboardBase):
    def test_new_organisation_starts_at_zero(self):
        d = self.dash()
        self.assertEqual(d['insights'], {'shortlisted_candidates': 0, 'on_shortlists': 0, 'at_shortlisted_stage': 0,
                                         'verification_waiting': 0, 'verification_accepted': 0})
        self.assertEqual((d['activity'], d['applications_total'], d['jobs_by_status']), ([], 0, {}))

    def test_counts_follow_real_records(self):
        job = self.published_job()
        self.create_job(title='Draft role')
        self.apply(job['id'])
        self.shortlist()
        self.shortlist('Second list')
        d = self.dash()
        self.assertEqual(d['jobs_by_status'], {'active': 1, 'draft': 1})
        self.assertEqual(d['applications_total'], 1)
        self.assertEqual((d['insights']['shortlisted_candidates'], d['insights']['on_shortlists']), (1, 1))
        app_id = d['recent_applications'][0]['application_id']
        _api(self.rec, 'post', f'/api/recruiter/applications/{app_id}/stage', json={'stage': 'shortlisted'})
        i = self.dash()['insights']
        # the same person on two lists and at the stage is still one candidate
        self.assertEqual((i['shortlisted_candidates'], i['at_shortlisted_stage']), (1, 1))

        req_id = self.ask()
        self.assertEqual(self.dash()['insights']['verification_waiting'], 1)
        _api(self.stu, 'post', f'/api/candidate/verification_requests/{req_id}/respond', json={'action': 'accept'})
        i = self.dash()['insights']
        self.assertEqual((i['verification_waiting'], i['verification_accepted']), (0, 1))

    def test_other_organisations_and_roles_see_nothing(self):
        job = self.published_job()
        self.visible()
        self.apply(job['id'])
        self.shortlist()
        self.ask()
        self.verify_org(self.rec2)
        d = self.dash(self.rec2)
        self.assertEqual(d['activity'], [])
        self.assertEqual(set(d['insights'].values()), {0})
        self.assertEqual(self.recs(self.rec2)['reason'], 'no_published_jobs')
        for client, code in ((self.stu, 403), (self.adm, 403), (app.test_client(), 401)):
            for url in ('/api/recruiter/dashboard', '/api/recruiter/dashboard/recommendations'):
                self.assertEqual(client.get(url).status_code, code)


class ActivityTests(DashboardBase):
    def test_every_kind_of_event_appears_newest_first(self):
        job = self.published_job()
        self.apply(job['id'])
        self.shortlist()
        app_id = self.dash()['recent_applications'][0]['application_id']
        _api(self.rec, 'post', f'/api/recruiter/applications/{app_id}/stage', json={'stage': 'under_review'})
        _api(self.rec, 'post', f'/api/recruiter/applications/{app_id}/stage', json={'stage': 'shortlisted'})
        self.ask()
        items = self.dash()['activity']
        self.assertEqual([a['at'] for a in items], sorted((a['at'] for a in items), reverse=True))
        self.assertEqual({(a['type'], a['action']) for a in items},
                         {('application', 'applied'), ('job', 'published'), ('shortlist', 'added'),
                          ('shortlist', 'stage'), ('verification', 'requested')})
        self.assertTrue(all(a['candidate_name'] == 'Asha Rao' and a['candidate_ref'] == self.ref()
                            for a in items if a['type'] != 'job'))
        self.assertNotIn('@', json.dumps(items))       # no email address of anybody

    def test_job_events(self):
        draft = self.create_job(title='Draft role')
        self.assertEqual([(a['action'], a['job_title']) for a in self.activity('job')], [('created', 'Draft role')])
        self.verify_org(self.rec)
        url = f"/api/recruiter/jobs/{draft['id']}"
        self.rec.post(url + '/publish')
        self.assertEqual([a['action'] for a in self.activity('job')], ['published'])
        self.rec.put(url, json={'title': 'Renamed role'})
        self.rec.post(url + '/close')
        self.assertEqual([a['action'] for a in self.activity('job')], ['closed', 'updated', 'published'])
        self.rec.post(url + '/publish')
        self.assertEqual([a['action'] for a in self.activity('job')], ['reopened', 'updated', 'published'])

    def test_verification_answers(self):
        self.verify_org(self.rec)
        self.visible()
        req_id = self.ask()
        _api(self.stu, 'post', f'/api/candidate/verification_requests/{req_id}/respond', json={'action': 'decline'})
        self.assertEqual([(a['action'], a['skill_name']) for a in self.activity('verification')], [('declined', 'sql')])

    def test_name_disappears_when_the_student_stops_sharing(self):
        self.verify_org(self.rec)
        self.visible()
        self.shortlist()
        self.ask()
        self.assertEqual(self.activity('shortlist')[0]['candidate_name'], 'Asha Rao')
        self.visible(on=False)
        d = self.dash()
        self.assertEqual(len(d['activity']), 2)
        self.assertTrue(all(a['candidate_name'] is None and a['candidate_ref'] is None for a in d['activity']))
        self.assertEqual(d['activity'][0]['action'], 'closed')
        self.assertEqual(d['insights']['verification_waiting'], 0)
        self.assertNotIn('Asha', json.dumps(d))
        with app.app_context():
            self.assertEqual(SkillVerificationRequest.query.one().status, 'closed')

    def test_withdrawn_application_leaves_the_activity(self):
        job = self.published_job()
        self.apply(job['id'])
        self.assertEqual(len(self.activity('application')), 1)
        self.stu.post(f"/api/student/jobs/{job['id']}/withdraw")
        self.assertEqual(self.activity('application'), [])


class RecommendationTests(DashboardBase):
    def test_reasons_for_an_empty_list(self):
        self.assertEqual(self.recs(), {'candidates': [], 'total': 0, 'reason': 'organisation_not_verified'})
        self.verify_org(self.rec)
        self.create_job()                                       # a draft is not a published job
        self.assertEqual(self.recs()['reason'], 'no_published_jobs')

    def test_match_uses_the_existing_score_and_links_the_best_job(self):
        weak = self.published_job(title='Python and more', required_skills=['Python', 'Java', 'Kotlin', 'Swift'])
        best = self.create_job(title='Python role', required_skills=['Python'], preferred_skills=['SQL'])
        self.rec.post(f"/api/recruiter/jobs/{best['id']}/publish")
        self.assertEqual(self.recs()['reason'], 'no_matches')   # nobody opted in
        self.visible()
        body = self.recs()
        self.assertEqual((body['total'], body['reason']), (1, None))
        c = body['candidates'][0]
        self.assertEqual((c['name'], c['candidate_ref'], c['job']), ('Asha Rao', self.ref(),
                                                                   {'id': best['id'], 'title': 'Python role'}))
        self.assertEqual(c['verified_skills'], ['python'])      # sql is only a resume mention
        self.assertEqual((c['required_verified'], c['required_total'], c['other_matching_jobs']), (1, 1, 1))
        same = _api(self.rec, 'get', f"/api/recruiter/jobs/{best['id']}/matches")[1]['candidates'][0]['report']
        self.assertEqual((c['skill_fit_score'], c['fit_label']), (same['skill_fit_score'], same['fit_label']))
        self.assertEqual(self.rec.get(f"/api/recruiter/candidates/{c['candidate_ref']}?job_id={best['id']}").status_code, 200)
        self.assertNotIn('@', json.dumps(body))
        self.assertNotIn(str(weak['title']), json.dumps(body))

    def test_an_unverified_skill_is_not_enough(self):
        self.published_job(required_skills=['SQL'], preferred_skills=['Python'])
        self.visible()
        self.assertEqual(self.recs()['reason'], 'no_matches')

    def test_consent_and_visibility_are_respected(self):
        job = self.published_job()
        self.visible()
        self.assertEqual(self.recs()['total'], 1)
        self.visible(sections={'profile': True})                # skills section not shared
        self.assertEqual(self.recs()['total'], 0)
        self.visible(on=False)
        self.assertEqual(self.recs()['total'], 0)
        # applying to a job is not consent to be recommended for others
        self.apply(job['id'])
        self.assertEqual(self.recs()['total'], 0)
        self.visible()
        with app.app_context():
            db.session.get(Student, self.sid).is_active = False
            db.session.commit()
        self.assertEqual(self.recs()['total'], 0)

    def test_applied_and_finished_jobs_are_left_out(self):
        job = self.published_job()
        self.visible()
        self.apply(job['id'])
        self.assertEqual(self.recs()['reason'], 'no_matches')   # already in the pipeline
        second = self.create_job(title='Second role')
        self.rec.post(f"/api/recruiter/jobs/{second['id']}/publish")
        self.assertEqual(self.recs()['candidates'][0]['job']['title'], 'Second role')
        with app.app_context():
            from datetime import datetime
            db.session.get(JobListing, second['id']).deadline = datetime(2020, 1, 1)
            db.session.commit()
        self.assertEqual(self.recs()['total'], 0)

    def test_best_fit_first_and_revoked_organisation_loses_access(self):
        self.published_job(required_skills=['Python', 'SQL'], preferred_skills=[])
        self.visible()
        with app.app_context():
            for name in ('python', 'sql'):
                sk = Skill(student_id=self.other_sid, skill_name=name, source='resume')
                db.session.add(sk)
                db.session.flush()
                db.session.add(SkillVerification(student_id=self.other_sid, skill_id=sk.id, quiz_question_count=5,
                                                 quiz_correct_count=5, quiz_score_percent=100.0, verification_score=1.0))
            db.session.commit()
        bob = app.test_client()
        login(bob, 'bob@test.com')
        self.visible(bob)
        self.assertEqual([c['name'] for c in self.recs()['candidates']], ['Bob', 'Asha Rao'])
        res, body = _api(self.adm, 'post', f'/api/recruiter/admin/organisations/{self.org_id(self.rec)}/review',
                         json={'decision': 'revoked', 'note': 'Domain no longer owned'})
        self.assertEqual(res.status_code, 200, body)
        self.assertEqual(self.recs()['reason'], 'organisation_not_verified')


if __name__ == '__main__':
    unittest.main()
