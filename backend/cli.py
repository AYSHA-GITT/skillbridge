"""
Flask CLI commands.

    flask --app app jobs sync            run a synchronization now (respects the lease)
    flask --app app jobs sync-if-due     run only if the 2-hour schedule says it is due (for cron)
    flask --app app jobs status          show schedule, last runs and provider health
    flask --app app jobs run-scheduler   run the scheduler loop in the foreground
    flask --app app skills seed-questions [--skill X]
                                         insert curated quiz questions missing from the bank
    flask --app app resumes prune-orphans [--apply]
                                         list / delete uploaded resume files no account references
    flask --app app roadmaps audit       list stored roadmap plans that are only the built-in template
    flask --app app roadmaps regenerate [--skill X] [--apply]
                                         replace those by AI plans (default: dry run, no AI call);
                                         plans already on students' roadmaps are not changed
    flask --app app skills reextract [--apply]
                                         re-run skill extraction on every student's latest resume;
                                         reports (and with --apply removes) unverified skills that
                                         the corrected extractor no longer finds (e.g. false 'c', 'r',
                                         'java' produced by the old substring matcher)
    flask --app app users make-admin EMAIL
    flask --app app users test-email EMAIL
                                         check the MAIL_* settings used for password-reset e-mails
"""
import json

import click
from flask.cli import AppGroup

jobs_cli = AppGroup("jobs", help="Job discovery synchronization")
skills_cli = AppGroup("skills", help="Skill data maintenance")
users_cli = AppGroup("users", help="User administration")
resumes_cli = AppGroup("resumes", help="Uploaded resume file maintenance")
roadmaps_cli = AppGroup("roadmaps", help="Learning roadmap template maintenance")


def _generic_roadmaps():
    from utils import generation_state
    from utils.roadmap_generator import generation_key, generic_templates
    return {skill: {"days": len(rows), "retry_in_seconds": generation_state.seconds_until_retry(generation_key(skill))}
            for skill, rows in generic_templates().items()}


@roadmaps_cli.command("audit")
def roadmaps_audit():
    """Read-only: skills whose stored plan is the generic built-in template."""
    found = _generic_roadmaps()
    click.echo(json.dumps({"generic_plans": found, "count": len(found)}, indent=2))


@roadmaps_cli.command("regenerate")
@click.option("--skill", default=None, help="Only this skill")
@click.option("--apply", is_flag=True, help="Call the AI provider and store the result (default: dry run)")
def roadmaps_regenerate(skill, apply):
    """Replace generic stored plans by AI plans. Uses one AI request per skill."""
    from utils.roadmap_generator import ensure_roadmap_template
    found = {s: d for s, d in _generic_roadmaps().items() if skill is None or s.lower() == skill.strip().lower()}
    result = {}
    if apply:
        for name, info in found.items():
            result[name] = ensure_roadmap_template(name, "High" if info["days"] > 4 else "Medium").source
    click.echo(json.dumps({"mode": "applied" if apply else "dry-run (use --apply to regenerate)",
                           "generic_plans": found, "result": result}, indent=2))


@resumes_cli.command("prune-orphans")
@click.option("--apply", is_flag=True, help="Actually delete orphan files (default: dry run)")
def resumes_prune_orphans(apply):
    """List (and with --apply delete) uploaded resume files that no account references
    any more - e.g. left behind by accounts deleted before file cleanup existed."""
    from utils.resume_files import find_orphan_resume_files, delete_resume_files
    orphans, missing = find_orphan_resume_files()
    removed = delete_resume_files(orphans) if apply else 0
    click.echo(json.dumps({
        "mode": "applied" if apply else "dry-run (use --apply to delete)",
        "orphan_files": orphans,
        "orphan_count": len(orphans),
        "deleted": removed,
        "db_rows_whose_file_is_missing": missing,
    }, indent=2))


@skills_cli.command("seed-questions")
@click.option("--skill", default=None, help="Only this skill (default: every curated skill)")
def skills_seed_questions(skill):
    """Insert the reviewed, curated quiz questions (data/curated_questions.py) that are
    not in the question bank yet. Idempotent: existing questions are never duplicated."""
    from utils.question_bank_manager import seed_curated_questions, curated_coverage
    added = seed_curated_questions(skill)
    click.echo(json.dumps({"added": added, "coverage": curated_coverage()}, indent=2))


@users_cli.command("make-admin")
@click.argument("email")
def users_make_admin(email):
    """Grant the admin role to an existing account (self-registration cannot)."""
    from extensions import db
    from models import Student
    from utils.audit import audit
    s = Student.query.filter(db.func.lower(Student.email) == email.strip().lower()).first()
    if not s:
        raise click.ClickException(f"No account with email {email}")
    s.role = "admin"
    db.session.commit()
    audit("users.make_admin", actor_id=None, target=f"student:{s.id}", details={"via": "cli"})
    click.echo(f"{s.email} is now an admin.")


@users_cli.command("test-email")
@click.argument("to_email")
def users_test_email(to_email):
    """Send a test e-mail with the MAIL_* settings (checks password-reset delivery)."""
    from utils.password_reset import mail_configured, send_email
    if not mail_configured():
        raise click.ClickException("E-mail is not configured: set MAIL_SERVER, MAIL_PORT, "
                                   "MAIL_USERNAME, MAIL_PASSWORD and MAIL_FROM.")
    sent, reason = send_email(to_email, "SkillBridge e-mail test",
                              "This is a test message from SkillBridge. Password reset e-mails will be "
                              "delivered with these settings.")
    if not sent:
        raise click.ClickException(f"Sending failed: {reason}")
    click.echo(f"Test e-mail sent to {to_email}. Check the inbox and the spam folder.")


@jobs_cli.command("sync")
def jobs_sync():
    from utils.job_discovery.sync_service import run_job_sync
    click.echo(json.dumps(run_job_sync(trigger="cli"), indent=2, default=str))


@jobs_cli.command("sync-if-due")
def jobs_sync_if_due():
    from utils.job_discovery.scheduler import worker_owner
    from utils.job_discovery.sync_service import is_due, next_due_at, record_scheduler_heartbeat, run_job_sync
    record_scheduler_heartbeat(worker_owner("cron"))   # cron drives the schedule: count as alive
    if not is_due():
        click.echo(f"Not due. Next sync at {next_due_at().isoformat()}")
        return
    result = run_job_sync(trigger="scheduled")
    click.echo(f"Sync finished: status={result['status']} inserted={result['inserted_count']} "
               f"updated={result['updated_count']} expired={result['expired_count']}")


@jobs_cli.command("status")
def jobs_status():
    from models import JobListing, JobSyncRun
    from utils.job_discovery.sync_service import lease_status, next_due_at, provider_health, scheduler_status
    runs = JobSyncRun.query.order_by(JobSyncRun.started_at.desc()).limit(5).all()
    click.echo(json.dumps({
        "next_due_at": next_due_at().isoformat(),
        "scheduler": scheduler_status(),
        "lease": lease_status(),
        "jobs_by_status": {s: JobListing.query.filter_by(status=s).count()
                           for s in ("active", "stale", "expired", "sample")},
        "recent_runs": [r.to_dict() for r in runs],
        "providers": provider_health(),
    }, indent=2, default=str))


@jobs_cli.command("market-demand")
def jobs_market_demand():
    """Recompute skill demand per career from current postings (also runs after every sync)."""
    from utils.market_demand import compute_market_demand
    res = compute_market_demand(save=True)
    for career, d in res["careers"].items():
        top = ", ".join(f"{s} {round(p * 100)}%" for s, p in list(d["skill_share"].items())[:8])
        click.echo(f"{career:22} postings={d['postings']:4} weighting={'yes' if d['usable_for_weighting'] else 'no '} {top}")


@jobs_cli.command("run-scheduler")
def jobs_run_scheduler():
    from flask import current_app
    from utils.job_discovery.scheduler import run_forever
    run_forever(current_app._get_current_object())


@skills_cli.command("reextract")
@click.option("--apply", is_flag=True, help="Actually delete stale unverified skills (default: dry run)")
def skills_reextract(apply):
    from extensions import db
    from models import Resume, Skill, SkillVerification
    from utils.skill_extractor import extract_skills

    verified_ids = {v.skill_id for v in SkillVerification.query.all()}
    report = []
    for resume in Resume.query.filter_by(is_latest=True).all():
        if not resume.parsed_text:
            continue
        found = {e["skill_name"]: e for e in extract_skills(resume.parsed_text)}
        for skill in Skill.query.filter_by(student_id=resume.student_id).all():
            key = skill.skill_name.lower().strip()
            if key in found:
                e = found[key]
                skill.evidence_strength = e["evidence_strength"]
                skill.evidence = json.dumps(e["evidence"])
                skill.extraction_explanation = e["explanation"][:400]
                skill.category = e["category"]
                skill.extraction_confidence = e["extraction_confidence"]
            elif skill.id not in verified_ids:
                report.append({"student_id": resume.student_id, "skill": skill.skill_name, "skill_id": skill.id})
                if apply:
                    db.session.delete(skill)
    if apply:
        db.session.commit()
    else:
        db.session.rollback()
    click.echo(json.dumps({"mode": "applied" if apply else "dry-run (use --apply to delete)",
                           "unsupported_unverified_skills": report}, indent=2))
