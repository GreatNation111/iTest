import json
import re
import unittest
from html.parser import HTMLParser
from unittest.mock import patch
from xml.etree import ElementTree as ET

from app import create_app
from app.extensions import db
from app.landing.agent_readiness import INDEXABLE, ORIGIN, markdown_path, representation
from app.models import User


class VisibleContent(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.text = []
        self.headings = []
    def handle_starttag(self, tag, attrs):
        if tag in ('head', 'script', 'style', 'svg'):
            self.skip += 1
        if not self.skip and re.fullmatch(r'h[1-6]', tag):
            self.headings.append(int(tag[1]))
    def handle_endtag(self, tag):
        if tag in ('head', 'script', 'style', 'svg'):
            self.skip = max(0, self.skip - 1)
    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)


class AgentReadiness(unittest.TestCase):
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

    def test_negotiation_qualities(self):
        cases = {
            None: 'html', '*/*': 'html', 'text/*': 'html',
            'text/html': 'html', 'text/markdown': 'markdown',
            'text/html;q=0.8,text/markdown;q=1': 'markdown',
            'text/html;q=1,text/markdown;q=0.5': 'html',
            'text/html,text/markdown': 'markdown',
            'text/markdown;q=0,*/*;q=1': 'html',
            'text/html;q=0,text/markdown;q=0,*/*;q=1': 'not-acceptable',
            'application/pdf': 'not-acceptable',
            'text/html;q=0,text/*;q=0.8': 'markdown',
        }
        for value, meaning in cases.items():
            with self.subTest(value=value):
                self.assertEqual(representation(value), meaning)

    def test_home_raw_html_and_schema(self):
        page = self.client.get('/', headers={'Accept': 'text/html'})
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('text/html', page.content_type)
        self.assertIn('Accept', page.vary)
        self.assertIn('Cookie', page.vary)
        self.assertIn('JUPEB &amp; IJMB Exam Preparation', html)
        self.assertIn('href="https://itest.ng/"', html)
        self.assertIn('property="og:type" content="website"', html)
        self.assertIn('property="og:image"', html)
        self.assertIn('lang="en-NG"', html)
        self.assertIn('href="/index.md"', html)
        self.assertIn('rel="describedby" href="/llms.txt"', html)
        self.assertIn('id="l3TryCard"', html)
        graph = [json.loads(block) for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
        app, org, website, webpage = graph
        self.assertEqual(website['name'], 'iTEST')
        self.assertEqual(webpage['mainEntity']['@id'], app['@id'])
        self.assertEqual(app['brand']['name'], 'iTEST')
        self.assertEqual(app['publisher']['@id'], org['@id'])
        self.assertEqual(app['@type'], 'SoftwareApplication')
        self.assertIn('JUPEB exam preparation', app['keywords'])
        self.assertEqual(org['@type'], 'Organization')
        self.assertEqual(org['address']['addressCountry'], 'NG')
        self.assertTrue(org['email'])
        parser = VisibleContent()
        parser.feed(html)
        self.assertGreater(len(' '.join(parser.text).strip()), 500)
        self.assertEqual(parser.headings.count(1), 1)
        self.assertTrue(all(b <= a + 1 for a, b in zip(parser.headings, parser.headings[1:])))

    def test_company_search_console_tag_is_on_canonical_public_homepage(self):
        origin = 'https://itest.ng'
        tag = b'<meta name="google-site-verification" content="TfkTyn1neo_GqUptS_x1fb15HANVvji-HlsWQrUnaEk" />'
        homepage = self.client.get('/', base_url=origin, headers={'Accept': 'text/html'})
        self.assertEqual(homepage.status_code, 200)
        self.assertIn(tag, homepage.data.split(b'</head>', 1)[0])
        self.assertIn(b'<link rel="canonical" href="https://itest.ng/">', homepage.data)
        self.assertNotIn(tag, self.client.get('/', base_url=origin, headers={'Accept': 'text/markdown'}).data)
        self.assertNotIn(tag, self.client.get('/login', base_url=origin).data)
        self.assertNotIn(tag, self.client.get('/pricing', base_url=origin).data)
        self.assertEqual(self.client.get('/dashboard', base_url=origin).status_code, 302)
        self.assertEqual(self.client.get('/api/users/me', base_url=origin).status_code, 401)

    def test_public_endpoints_and_direct_markdown(self):
        for path in INDEXABLE:
            with self.subTest(path=path):
                html = self.client.get(path, headers={'Accept': 'text/html'})
                self.assertEqual(html.status_code, 200)
                self.assertIn('Accept', html.vary)
                p = VisibleContent()
                p.feed(html.get_data(as_text=True))
                self.assertGreater(len(re.sub(r'\s+', ' ', ' '.join(p.text)).strip()), 500)
                self.assertIn('href="' + ORIGIN + path + '"', html.get_data(as_text=True))
                md = self.client.get(path, headers={'Accept': 'text/markdown'})
                self.assertEqual(md.status_code, 200)
                self.assertEqual(md.mimetype, 'text/markdown')
                self.assertIn('Accept', md.vary)
                self.assertGreater(len(md.data), 500)
                self.assertNotIn(b'<script', md.data)
                self.assertNotIn(b'csrf-token', md.data)
                self.assertNotIn(b'<svg', md.data)
                self.assertTrue(md.data.startswith(b'# '))
                direct = self.client.get(markdown_path(path))
                self.assertEqual(direct.status_code, 200)
                self.assertEqual(direct.mimetype, 'text/markdown')
                self.assertIn(f'<{markdown_path(path)}>;', direct.headers['Link'])
                self.assertNotIn('.md.md', direct.headers['Link'])

    def test_404_and_406_and_head(self):
        missing = '/__ora-404-probe-68jt4atp'
        md = self.client.get(missing, headers={'Accept': 'text/markdown'})
        self.assertEqual(md.status_code, 404)
        self.assertEqual(md.mimetype, 'text/markdown')
        self.assertIn(b'/llms.txt', md.data)
        self.assertEqual(self.client.get(missing).status_code, 404)
        self.assertEqual(self.client.get(missing).mimetype, 'text/html')
        self.assertEqual(self.client.get('/not-a-page.md').status_code, 404)
        md = self.client.head('/', headers={'Accept': 'text/markdown'})
        self.assertEqual(md.mimetype, 'text/markdown')
        self.assertEqual(md.data, b'')
        self.assertEqual(self.client.get('/', headers={'Accept': 'image/jpeg'}).status_code, 406)
        self.assertEqual(self.client.get('/health', headers={'Accept': 'text/markdown'}).json, {'status': 'ok'})

    def test_public_files_and_taxonomy_api(self):
        sitemap = self.client.get('/sitemap.xml')
        self.assertEqual(sitemap.mimetype, 'application/xml')
        root = ET.fromstring(sitemap.data)
        ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        self.assertEqual({u.find('s:loc', ns).text for u in root}, {ORIGIN + p for p in INDEXABLE})
        for u in root:
            self.assertRegex(u.find('s:lastmod', ns).text, r'^\d{4}-\d{2}-\d{2}$')
        robots = self.client.get('/robots.txt')
        self.assertIn(b'Sitemap: https://itest.ng/sitemap.xml', robots.data)
        llms = self.client.get('/llms.txt')
        self.assertEqual(llms.status_code, 200)
        self.assertIn(b'## When to use iTEST', llms.data)
        for path in re.findall(r'https://itest\.ng(/[^)\s]+\.md)', llms.get_data(as_text=True)):
            self.assertEqual(self.client.get(path).mimetype, 'text/markdown')
        api = self.client.get('/api/taxonomy/overview', headers={'Accept': 'application/json'})
        self.assertEqual(api.status_code, 200)
        self.assertEqual(set(api.json), {'categories', 'sessions', 'subjects'})
        self.assertIn(b'GET https://itest.ng/api/taxonomy/overview', self.client.get('/api-docs.md').data)
        self.assertEqual(self.client.get('/static/brand/itest-pwa-512.png').mimetype, 'image/png')
        self.assertEqual(self.client.get('/manifest.webmanifest').status_code, 200)
        self.assertEqual(self.client.get('/sw.js').status_code, 200)

    def test_existing_auth_behavior_and_private_account_is_not_markdown(self):
        page = self.client.get('/link-ies')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'/auth/login?next=/link-ies', page.data)
        self.assertIn(b'Continue with your IES account', page.data)
        api_before = self.client.get('/link-ies', headers={'Accept': 'application/json'})
        self.assertEqual(api_before.status_code, 401)
        self.assertEqual(self.client.post('/link-ies').status_code, 302)
        user = User(id='private-test', ica_sub='private-sub', email='private@example.com', full_name='Private Name', role='student', onboarded=True)
        db.session.add(user)
        db.session.commit()
        with self.client.session_transaction() as session:
            session['access_token'] = 'test-token'
            session['test_user_id'] = user.id
        self.assertTrue(self.client.get('/').location.endswith('/dashboard'))
        personal = self.client.get('/link-ies', headers={'Accept': 'text/markdown'})
        self.assertEqual(personal.mimetype, 'text/html')
        self.assertIn(b'Private Name', personal.data)
        self.assertIn(b'noindex, nofollow', personal.data)
        public = self.client.get('/link-ies.md')
        self.assertEqual(public.mimetype, 'text/markdown')
        self.assertNotIn(b'Private Name', public.data)
        self.assertEqual(self.client.get('/api/users/me').mimetype, 'application/json')


if __name__ == '__main__':
    unittest.main()
