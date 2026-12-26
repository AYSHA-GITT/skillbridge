"""
Read-only figures for the recruiter dashboard: hiring insights, recent activity and
recommended candidates.

Everything is computed from the organisation's own records. Students are named only while
utils.recruiting.access_for() still allows it, and recommendations use the same opt-in,
passport filter and skill-fit score as candidate search.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List

from extensions import db
from models import (ApplicationEvent, CandidateDiscoverySetting, CandidateShortlist, JobApplication, JobListing,
                    Organisation, ShortlistEntry, SkillVerificationRequest, Student)
from utils.recruiting import (access_for, candidate_passport, candidate_ref, compatibility_report, job_target,
                              stage_label)

ACTIVITY_PER_TYPE = 6
RECOMMENDATION_LIMIT = 6

VERIFICATION_ACTIVITY = {     # status: (what happened, column holding when)
    'pending': ('requested', 'created_at'),
    'accepted': ('accepted', 'responded_at'),
    'completed': ('completed', 'completed_at'),
    'declined': ('declined', 'responded_at'),
    'cancelled': ('cancelled', 'closed_at'),
    'closed': ('closed', 'closed_at'),
}


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def _shared_applications(org_id: int):
    return (JobApplication.query.join(JobListing, JobApplication.job_id == JobListing.id)
            .filter(JobListing.organisation_id == org_id, JobApplication.share_consent_at.isnot(None)))


def hiring_insights(org_id: int) -> Dict[str, int]:
    listed = {sid for (sid,) in db.session.query(ShortlistEntry.student_id)
              .join(CandidateShortlist, ShortlistEntry.shortlist_id == CandidateShortlist.id)
              .filter(CandidateShortlist.organisation_id == org_id)}
    staged = {a.student_id for a in _shared_applications(org_id).filter(JobApplication.stage == 'shortlisted')}
    requests = SkillVerificationRequest.query.filter_by(organisation_id=org_id)
    return {
        'shortlisted_candidates': len(listed | staged),
        'on_shortlists': len(listed),
        'at_shortlisted_stage': len(staged),
        'verification_waiting': requests.filter_by(status='pending').count(),
        'verification_accepted': requests.filter_by(status='accepted').count(),
    }


def recent_activity(org: Organisation, per_type: int = ACTIVITY_PER_TYPE) -> List[Dict[str, Any]]:
    """The latest applications, job changes, shortlist and verification events, newest first."""
    names: Dict[int, Dict[str, Any]] = {}

    def candidate(student_id):
        if student_id not in names:
            student = db.session.get(Student, student_id)
            shared = student is not None and access_for(org, student) is not None
            # No consent any more: the event stays, who it was does not
            names[student_id] = {'candidate_name': student.name if shared else None,
                                 'candidate_ref': candidate_ref(student_id) if shared else None}
        return names[student_id]

    items: List[Dict[str, Any]] = []

    def add(kind, action, at, **details):
        if at:
            items.append({'type': kind, 'action': action, 'at': _aware(at), **details})

    for a in _shared_applications(org.id).order_by(JobApplication.applied_at.desc()).limit(per_type):
        add('application', 'applied', a.applied_at, job_id=a.job_id, job_title=a.job.title,
            detail=stage_label(a.stage or 'new'), **candidate(a.student_id))

    job_events = []
    for j in JobListing.query.filter_by(organisation_id=org.id):
        if j.posting_date is None:
            job_events.append(('created', j.first_seen_at, j))
        else:
            job_events.append(('published', j.posting_date, j))
            # Reopening keeps the first publication date and only renews last_verified_at
            if j.status == 'active' and j.last_verified_at and j.last_verified_at > j.posting_date:
                job_events.append(('reopened', j.last_verified_at, j))
        job_events.append(('updated', j.last_changed_at, j))
        if j.status in ('closed', 'expired'):
            job_events.append((j.status, j.expired_at, j))
    job_events = sorted((e for e in job_events if e[1]), key=lambda e: e[1], reverse=True)[:per_type]
    for action, at, j in job_events:
        add('job', action, at, job_id=j.id, job_title=j.title)

    shortlist_events = []
    entries = (db.session.query(ShortlistEntry, CandidateShortlist)
               .join(CandidateShortlist, ShortlistEntry.shortlist_id == CandidateShortlist.id)
               .filter(CandidateShortlist.organisation_id == org.id)
               .order_by(ShortlistEntry.added_at.desc()).limit(per_type))
    for entry, shortlist in entries:
        shortlist_events.append((entry.added_at, 'added', entry.student_id, {'shortlist_name': shortlist.name}))
    moves = (db.session.query(ApplicationEvent, JobApplication)
             .join(JobApplication, ApplicationEvent.application_id == JobApplication.id)
             .join(JobListing, JobApplication.job_id == JobListing.id)
             .filter(JobListing.organisation_id == org.id, JobApplication.share_consent_at.isnot(None),
                     ApplicationEvent.to_stage == 'shortlisted')
             .order_by(ApplicationEvent.created_at.desc()).limit(per_type))
    for event, application in moves:
        shortlist_events.append((event.created_at, 'stage', application.student_id,
                                 {'job_id': application.job_id, 'job_title': application.job.title}))
    shortlist_events = sorted((e for e in shortlist_events if e[0]), key=lambda e: e[0], reverse=True)[:per_type]
    for at, action, student_id, details in shortlist_events:
        add('shortlist', action, at, **details, **candidate(student_id))

    latest = db.func.coalesce(SkillVerificationRequest.completed_at, SkillVerificationRequest.closed_at,
                              SkillVerificationRequest.responded_at, SkillVerificationRequest.created_at)
    for r in (SkillVerificationRequest.query.filter_by(organisation_id=org.id)
              .order_by(latest.desc()).limit(per_type)):
        action, column = VERIFICATION_ACTIVITY[r.status]
        add('verification', action, getattr(r, column) or r.created_at, skill_name=r.skill_name,
            **candidate(r.student_id))

    items.sort(key=lambda i: i['at'], reverse=True)
    for i in items:
        i['at'] = i['at'].isoformat()
    return items


def recommend_candidates(org: Organisation, limit: int = RECOMMENDATION_LIMIT) -> Dict[str, Any]:
    """
    Candidates visible to verified employers who hold at least one VERIFIED skill that a
    published job requires, each with their best-fitting job. Jobs they already applied to
    are left out, because those applications are in the pipeline.
    """
    def result(reason=None, found=()):
        return {'candidates': list(found)[:limit], 'total': len(found), 'reason': reason}

    if not org.is_verified:
        return result('organisation_not_verified')
    now = datetime.now(timezone.utc)
    jobs = [j for j in JobListing.query.filter_by(organisation_id=org.id, status='active')
            .order_by(JobListing.id.desc()) if not j.deadline or _aware(j.deadline) > now]
    if not jobs:
        return result('no_published_jobs')
    targets = [job_target(j) for j in jobs]

    found = []
    for setting in (CandidateDiscoverySetting.query.filter_by(is_discoverable=True)
                    .order_by(CandidateDiscoverySetting.id.asc()).limit(1000)):
        student = db.session.get(Student, setting.student_id)
        access = access_for(org, student) if student else None
        if not access or access['basis'] != 'discovery':
            continue
        passport = candidate_passport(student, access)
        if not any(s['status'] == 'verified' for s in passport.get('skills') or []):
            continue
        applied = {a.job_id for a in access['applications']}
        reports = [r for r in (compatibility_report(passport, t) for t in targets if t['id'] not in applied)
                   if r['skill_fit_score'] is not None and r['summary']['required_verified']]
        if not reports:
            continue
        best = max(reports, key=lambda r: (r['skill_fit_score'], r['summary']['required_verified']))
        found.append({
            'candidate_ref': setting.candidate_ref,
            'name': passport['name'],
            'headline': (passport.get('profile') or {}).get('headline', ''),
            'verified_skills': [r['skill'] for r in best['required'] + best['preferred'] if r['verified']],
            'job': best['job'],
            'skill_fit_score': best['skill_fit_score'],
            'fit_label': best['fit_label'],
            'required_verified': best['summary']['required_verified'],
            'required_total': best['summary']['required_total'],
            'other_matching_jobs': len(reports) - 1,
        })
    found.sort(key=lambda c: (-c['skill_fit_score'], -c['required_verified']))
    return result(None if found else 'no_matches', found)
