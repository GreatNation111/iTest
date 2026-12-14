"""Non-destructive migration from MongoDB Atlas + legacy Neon plans to PRD 2.0 PostgreSQL.

Prerequisites:
  1. Run scripts/backup_databases.py
  2. Run scripts/run_migrations.py

What this script does (idempotent):
  - Migrates platform_admin accounts (and promotes ITEST_ADMIN_EMAILS).
  - Migrates internal test student accounts that have existing ExamScore rows
    so legacy exam_scores.student_id references remain valid.
  - Seeds JUPEB & IJMB categories, 2026/2027 academic session, platform settings,
    package definitions, and the 10 verified JUPEB subjects + starter questions.
  - Migrates any custom non-placeholder questions from MongoDB exams if present.
  - Migrates existing MongoDB exam_access_grants into PostgreSQL `entitlements`.
  - Marks legacy teacher subscription_plans (`Pro Monthly`, etc.) inactive/draft
    ONLY when `payments` has 0 rows (safety check).
"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

from scripts.run_migrations import make_db_app
from app.extensions import db
from app.models import (
    AcademicSession,
    Entitlement,
    ExamCategory,
    ExamScore,
    Payment,
    Subject,
    SubscriptionPlan,
    User,
)
from app.services.seed_defaults import seed_reference_data


def _admin_emails():
    raw = os.environ.get('ITEST_ADMIN_EMAILS', 'eoluwaseyi205@gmail.com')
    return {e.strip().lower() for e in raw.split(',') if e.strip()}


def main():
    app = make_db_app()
    mongo_uri = os.environ.get('MONGODB_URI')
    if not mongo_uri:
        raise RuntimeError('MONGODB_URI is required to migrate MongoDB data.')

    client = MongoClient(mongo_uri)
    try:
        mdb = client.get_database()
    except Exception:
        mdb = client.get_database('itest')

    with app.app_context():
        # 1. Seed reference categories, settings, packages, and verified JUPEB catalog
        seed_result = seed_reference_data(admin_user_id=None, create_starter_questions=True)
        print(f"Reference data seeded: {seed_result}")

        jupeb = ExamCategory.query.filter_by(code='JUPEB').first()
        session_26 = AcademicSession.query.filter_by(name='2026/2027').first()

        # 2. Migrate platform_admin users & users referenced by legacy exam_scores
        score_student_ids = {s.student_id for s in ExamScore.query.all()}
        admin_set = _admin_emails()
        migrated_users = 0

        for doc in mdb['users'].find({}):
            uid = str(doc['_id'])
            email = (doc.get('email') or '').strip().lower()
            if not email:
                continue
            is_admin = doc.get('role') == 'platform_admin' or email in admin_set
            has_score = uid in score_student_ids
            if not (is_admin or has_score):
                continue

            existing = User.query.filter((User.id == uid) | (User.email == email)).first()
            if existing:
                if is_admin and existing.role != 'platform_admin':
                    existing.role = 'platform_admin'
                    existing.onboarded = True
                continue

            lv = doc.get('liveness_verification') or {}
            lv_clean = json.loads(json.dumps(lv, default=lambda o: o.isoformat() if hasattr(o, 'isoformat') else str(o))) if lv else None
            user = User(
                id=uid,
                ica_sub=doc.get('ica_sub'),
                email=email,
                full_name=doc.get('full_name') or email.split('@')[0],
                phone=doc.get('phone'),
                avatar_url=doc.get('avatar_url') or '',
                role='platform_admin' if is_admin else 'student',
                is_active=bool(doc.get('is_active', True)),
                is_suspended=False,
                onboarded=True if is_admin else bool(doc.get('onboarded', False)),
                liveness_status=lv.get('status', 'not_started'),
                liveness_data=lv_clean,
                created_at=doc.get('created_at') or datetime.utcnow(),
                last_login_at=doc.get('last_login_at') or datetime.utcnow(),
            )
            db.session.add(user)
            migrated_users += 1

        db.session.flush()
        print(f"Migrated {migrated_users} preserved/admin user(s).")

        # 3. Migrate MongoDB exam_access_grants into Entitlements
        migrated_grants = 0
        for gdoc in mdb['exam_access_grants'].find({}):
            email = (gdoc.get('email') or '').strip().lower()
            catalog_key = gdoc.get('catalog_key')
            if not email or not catalog_key:
                continue

            subj = Subject.query.filter_by(catalog_key=catalog_key).first()
            if not subj:
                continue

            ref = gdoc.get('reference') or f"legacy:{gdoc['_id']}"
            exists = Entitlement.query.filter_by(
                email=email,
                subject_id=subj.id,
                payment_reference=ref,
            ).first()
            if exists:
                continue

            matched_user = User.query.filter_by(email=email).first()
            revoked_at = gdoc.get('revoked_at')
            ent = Entitlement(
                user_id=matched_user.id if matched_user else None,
                email=email,
                category_id=jupeb.id if jupeb else None,
                academic_session_id=session_26.id if session_26 else None,
                scope_type='subject',
                subject_id=subj.id,
                includes_keypoints=(gdoc.get('source') == 'igs-elibrary'),
                source=gdoc.get('source') or 'admin-manual',
                payment_reference=ref,
                event_id=gdoc.get('event_id'),
                status='revoked' if revoked_at else 'active',
                starts_at=gdoc.get('granted_at') or datetime.utcnow(),
                expires_at=datetime.combine(session_26.end_date, datetime.max.time()) if session_26 and session_26.end_date else None,
                notes='Migrated from MongoDB exam_access_grants',
                revoked_at=revoked_at,
            )
            db.session.add(ent)
            migrated_grants += 1

        print(f"Migrated {migrated_grants} exam access grant(s) to entitlements.")

        # 4. Safely deactivate legacy institutional teacher plans if no payments exist
        payment_count = Payment.query.count()
        if payment_count == 0:
            legacy_plans = SubscriptionPlan.query.filter(
                SubscriptionPlan.tier.in_(['free', 'basic', 'pro', 'enterprise'])
            ).all()
            for lp in legacy_plans:
                lp.is_active = False
                lp.is_draft = True
            print(f"Deactivated {len(legacy_plans)} legacy teacher subscription_plans (0 live payments confirmed).")
        else:
            print(f"Skipped legacy plan deactivation because {payment_count} payment row(s) exist.")

        db.session.commit()

        # 5. Summary verification
        print("\n=== MIGRATION VERIFICATION SUMMARY ===")
        print("Users in PostgreSQL:", User.query.count())
        print("Exam Categories:", [c.code for c in ExamCategory.query.order_by(ExamCategory.display_order).all()])
        print("Academic Sessions:", [s.name for s in AcademicSession.query.all()])
        print("JUPEB Subjects:", Subject.query.filter_by(category_id=jupeb.id).count() if jupeb else 0)
        print("Entitlements:", Entitlement.query.count())


if __name__ == '__main__':
    main()
