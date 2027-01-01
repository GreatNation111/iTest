"""The public copyright year follows Nigeria's calendar without redeploying."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from flask import render_template

from app import create_app
from app.extensions import db


class CopyrightYearTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_footer_rolls_over_at_nigerian_midnight_in_same_app(self):
        before = datetime(2026, 12, 31, 22, 59, 59, tzinfo=timezone.utc)
        after = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)
        next_year = datetime(2027, 12, 31, 23, 0, tzinfo=timezone.utc)
        with patch('app.datetime', wraps=datetime) as clock:
            for moment, expected in ((before, 2026), (after, 2027), (next_year, 2028)):
                clock.now.side_effect = lambda tz, instant=moment: instant.astimezone(tz)
                for path in ('/', '/pricing', '/about', '/contact', '/privacy', '/terms',
                             '/link-ies', '/api-docs', '/login', '/register'):
                    with self.subTest(path=path, year=expected):
                        response = self.client.get(path, headers={'Accept': 'text/html'})
                        self.assertEqual(response.status_code, 200)
                        html = response.get_data(as_text=True)
                        self.assertRegex(html, rf'(?:&copy;|©) {expected} IGLOBALS')
                with self.app.test_request_context('/'):
                    self.assertIn(f'&copy; {expected} IGLOBALS',
                                  render_template('base.html'))

    def test_historical_revision_date_stays_unchanged(self):
        with patch('app.datetime', wraps=datetime) as clock:
            clock.now.side_effect = lambda tz: datetime(2028, 1, 1, tzinfo=tz)
            response = self.client.get('/privacy', headers={'Accept': 'text/html'})
            self.assertEqual(response.status_code, 200)
            self.assertIn('December 2026', response.get_data(as_text=True))
