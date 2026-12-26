"""Migrations with existing data: old schema -> upgrade -> roll back -> upgrade again.
Run from backend/ with DATABASE_URL set to an EMPTY throw-away PostgreSQL database."""
import os
import sys

import flask_sqlalchemy
flask_sqlalchemy.SQLAlchemy.create_all = lambda self, *a, **k: None   # app.py calls it on import; here it would hide the migrations
sys.path.insert(0, os.getcwd())
from datetime import datetime  # noqa: E402
from app import app  # noqa: E402
from extensions import db  # noqa: E402
from flask_migrate import check, downgrade, upgrade  # noqa: E402
from models import QuestionBank, Skill, SkillGap, SkillVerification, Student, StudyPlan  # noqa: E402

OLD, HEAD = "a3d8f1c6e2b7", "c7f4a1d8e6b3"
NEW = {"content_generation_states", "quiz_question_history", "learning_resource_cache", "api_usage"}
lines = []


def tables():
    return set(db.inspect(db.engine).get_table_names())


def revision():
    return db.session.execute(db.text("select version_num from alembic_version")).scalar()


def snapshot():
    out = {t: sorted(map(repr, db.session.execute(db.text(f'select * from "{t}"')).fetchall()))
           for t in sorted(tables() - NEW - {"alembic_version"})}
    db.session.rollback()
    db.session.remove()
    return out


def step(name, ok):
    lines.append(f"{'PASS' if ok else 'FAIL'} {name}")
    print(lines[-1], flush=True)


with app.app_context():
    assert db.engine.dialect.name == "postgresql" and not tables(), "needs an empty PostgreSQL database"
    server = db.session.execute(db.text("show server_version")).scalar()
    db.session.remove()
    # The previous release: app start-up created its tables, then its migrations ran
    db.metadata.create_all(db.engine, tables=[t for t in db.metadata.sorted_tables if t.name not in NEW])
    upgrade(revision=OLD)
    step(f"empty database set up as the previous release ({OLD})", revision() == OLD and not NEW & tables())
    for i in range(3):
        st = Student(name=f"S{i}", email=f"s{i}@test.com", password_hash="x", college="C", course="B", target_career="data analyst")
        db.session.add(st)
        db.session.flush()
        sk = Skill(student_id=st.id, skill_name="sql")
        db.session.add_all([sk, SkillGap(student_id=st.id, missing_skill="excel", importance="High", category="Required")])
        db.session.flush()
        db.session.add(SkillVerification(student_id=st.id, skill_id=sk.id, quiz_question_count=5, quiz_correct_count=4, quiz_score_percent=80.0))
        for d in range(1, 8):
            db.session.add(StudyPlan(student_id=st.id, skill_name="excel", day_number=d, topic=f"T{d}", is_completed=d < 3,
                                     completed_on=datetime(2026, 12, d) if d < 3 else None))
    db.session.add(QuestionBank(skill_name="sql", question="Which clause filters groups?", option_a="HAVING", option_b="WHERE",
                                option_c="ORDER", option_d="LIMIT", correct_answer="A", difficulty="Easy"))
    db.session.commit()
    before = snapshot()
    rows = sum(map(len, before.values()))
    upgrade()
    step(f"upgraded to {HEAD}: 4 new tables", revision() == HEAD and NEW <= tables())
    step(f"all {rows} existing rows unchanged after the upgrade", rows > 30 and snapshot() == before)
    db.session.execute(db.text("insert into api_usage (provider, day, calls) values ('youtube', '2026-12-26', 3)"))
    db.session.commit()
    db.session.remove()
    downgrade(revision=OLD)
    step("rolled back: new tables gone, existing rows unchanged", revision() == OLD and not NEW & tables() and snapshot() == before)
    upgrade()
    step("applied again: existing rows unchanged", revision() == HEAD and NEW <= tables() and snapshot() == before)
    upgrade()
    try:
        check()
        step("database matches the models (no pending changes)", True)
    except SystemExit:
        step("database matches the models (no pending changes)", False)
ok = len(lines) == 6 and all(x.startswith("PASS") for x in lines)
print(f"::{'notice' if ok else 'error'} title=Migrations on PostgreSQL {server}::" + "%0A".join(lines))
sys.exit(not ok)
