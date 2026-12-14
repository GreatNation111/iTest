"""Idempotent schema migration runner for Neon PostgreSQL.

Creates all consolidated PRD 2.0 tables via SQLAlchemy metadata.create_all()
and applies safe, additive ALTER TABLE statements to legacy tables
(`subscription_plans`, `payments`, `exam_scores`) without touching existing data.

Usage:
    python scripts/run_migrations.py
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from dotenv import load_dotenv
from flask import Flask
from sqlalchemy import text

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

from config import config
from app.extensions import db
import app.models  # noqa: F401  registers all SQLAlchemy models


ALTER_STATEMENTS = [
    "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS tier TEXT",
    "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS interval TEXT",
    "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS paystack_plan_code TEXT",
    "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS is_draft BOOLEAN DEFAULT TRUE",
    "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS duration_days INTEGER",
    "ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS category_code TEXT",
    "ALTER TABLE payments ADD COLUMN IF NOT EXISTS academic_session_id INTEGER",
    "ALTER TABLE payments ADD COLUMN IF NOT EXISTS package_code TEXT",
    "ALTER TABLE payments ADD COLUMN IF NOT EXISTS reconciled_by_id TEXT",
    "ALTER TABLE payments ADD COLUMN IF NOT EXISTS reconciled_at TIMESTAMPTZ",
    "ALTER TABLE exam_scores ADD COLUMN IF NOT EXISTS is_graded BOOLEAN DEFAULT FALSE",
    "ALTER TABLE exam_scores ADD COLUMN IF NOT EXISTS results_published BOOLEAN DEFAULT FALSE",
]


def make_db_app():
    app = Flask(__name__)
    env_name = os.environ.get('FLASK_ENV', 'default')
    app.config.from_object(config.get(env_name, config['default']))
    db.init_app(app)
    return app


def main():
    app = make_db_app()
    with app.app_context():
        print('Creating consolidated PRD 2.0 tables (if not exists)...')
        db.create_all()

        print('Applying additive patches to legacy tables...')
        for stmt in ALTER_STATEMENTS:
            db.session.execute(text(stmt))
        db.session.commit()
        print('PostgreSQL schema migration complete.')


if __name__ == '__main__':
    main()
