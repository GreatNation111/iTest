"""Regression coverage for the public taxonomy contract and scoped errors."""
import json
import re
import unittest
from unittest.mock import patch

from sqlalchemy.exc import OperationalError

from app import create_app
from app.extensions import db
from app.landing.public_api import EXAMPLE, TAXONOMY_PATH
from app.models import AcademicSession, ExamCategory, Subject, Topic


class PublicTaxonomyContract(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        cat = ExamCategory(code='JUPEB', name='JUPEB', description=None)
        session = AcademicSession(name='2026/2027', is_current=True)
        db.session.add_all([cat, session])
        db.session.flush()
        subject = Subject(category_id=cat.id, code='MTH', name='Mathematics', catalog_key='jupeb-mathematics', description=None)
        db.session.add(subject)
        db.session.flush()
        db.session.add(Topic(subject_id=subject.id, name='Calculus', slug='calculus'))
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def check_schema(self, spec, schema, value):
        """Validate actual nested response field types against the published contract."""
        if '$ref' in schema:
            resolved = spec
            for segment in schema['$ref'][2:].split('/'):
                resolved = resolved[segment]
            return self.check_schema(spec, resolved, value)
        kind = schema['type']
        mapping = {'object': dict, 'array': list, 'string': str, 'integer': int, 'boolean': bool, 'null': type(None)}
        kinds = kind if isinstance(kind, list) else [kind]
        self.assertIn(type(value), [mapping[k] for k in kinds])
        if 'object' in kinds:
            self.assertEqual(set(value), set(schema['required']))
            for k, child in schema['properties'].items():
                self.check_schema(spec, child, value[k])
        elif 'array' in kinds:
            for item in value:
                self.check_schema(spec, schema['items'], item)
        elif 'integer' in kinds and 'minimum' in schema:
            self.assertGreaterEqual(value, schema['minimum'])

    def test_openapi_actual_taxonomy_and_published_example(self):
        result = self.client.get('/openapi.json')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.mimetype, 'application/json')
        spec = result.json
        self.assertEqual(spec['openapi'], '3.1.0')
        self.assertEqual(list(spec['paths']), [TAXONOMY_PATH])
        self.assertEqual(list(spec['paths'][TAXONOMY_PATH]), ['get'])
        operation = spec['paths'][TAXONOMY_PATH]['get']
        self.assertEqual(operation['operationId'], 'getExamTaxonomyOverview')
        self.assertTrue(operation['description'])
        self.assertEqual(operation['security'], [])
        r = self.client.get(TAXONOMY_PATH, headers={'Accept': 'application/json'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, 'application/json')
        schema = operation['responses']['200']['content']['application/json']['schema']
        self.check_schema(spec, schema, r.json)
        self.check_schema(spec, schema, EXAMPLE)
        self.assertIsNone(r.json['subjects'][0]['description'])
        self.assertEqual(r.json['subjects'][0]['topics'][0]['published_questions'], 0)
        self.assertNotIn('correct_answer', r.get_data(as_text=True))
        self.assertNotIn('question_text', r.get_data(as_text=True))
        self.assertNotIn('/api/sessions', json.dumps(spec))

    def test_api_errors_public_scope(self):
        for path, method, expected, expected_code in [
            ('/api/__unknown_public_probe', 'GET', 404, 'api_route_not_found'),
            ('/api', 'GET', 404, 'api_route_not_found'),
            (TAXONOMY_PATH, 'POST', 405, 'method_not_allowed'),
        ]:
            with self.subTest(path=path, method=method):
                response = self.client.open(path, method=method, headers={'Accept': 'application/json'})
                self.assertEqual(response.status_code, expected)
                self.assertEqual(response.mimetype, 'application/problem+json')
                self.assertEqual(response.json['status'], expected)
                self.assertEqual(response.json['code'], expected_code)
                self.assertTrue(response.json['resolution'])
                self.assertEqual(response.json['type'], 'about:blank')
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                if expected == 405:
                    self.assertEqual(set(response.headers['Allow'].split(', ')), {'GET', 'HEAD', 'OPTIONS'})
        # Existing private routes still demand credentials, and private method
        # errors are not replaced by the taxonomy handler.
        self.assertEqual(self.client.get('/api/users/me').status_code, 401)
        self.assertEqual(self.client.get('/api/users/me').mimetype, 'application/json')
        private_error = self.client.post('/api/users/me')
        self.assertEqual(private_error.status_code, 405)
        self.assertEqual(private_error.mimetype, 'text/html')
        self.assertEqual(self.client.get('/link-ies', headers={'Accept': 'application/json'}).status_code, 401)
        self.assertEqual(self.client.get('/exam/not-public').status_code, 302)
        self.assertEqual(self.client.get('/unknown-web-page', headers={'Accept': 'text/markdown'}).mimetype, 'text/markdown')

    def test_database_failure_is_safe_and_retryable(self):
        with patch('app.assessments.routes._taxonomy_overview',
                   side_effect=OperationalError('SECRET_SQL', {}, Exception('SECRET_DB_PASSWORD'))):
            r = self.client.get(TAXONOMY_PATH)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.mimetype, 'application/problem+json')
        self.assertEqual(r.json['code'], 'taxonomy_temporarily_unavailable')
        self.assertEqual(r.headers['Retry-After'], '30')
        self.assertNotIn('SECRET', r.get_data(as_text=True))
        spec = self.client.get('/openapi.json').json
        schema = spec['paths'][TAXONOMY_PATH]['get']['responses']['503']['content']['application/problem+json']['schema']
        self.check_schema(spec, schema, r.json)
        self.assertEqual(self.client.get(TAXONOMY_PATH).status_code, 200)

    def test_discovery_docs_and_fenced_markdown(self):
        result = self.client.get('/.well-known/api-catalog')
        self.assertEqual(result.content_type,
                         'application/linkset+json; profile="https://www.rfc-editor.org/info/rfc9727"')
        item = result.json['linkset'][0]
        self.assertEqual(item['anchor'], 'https://itest.ng' + TAXONOMY_PATH)
        self.assertEqual(item['service-desc'][0]['href'], 'https://itest.ng/openapi.json')
        for p, typ in [('/api-docs', 'text/html'), ('/api-docs.md', 'text/markdown')]:
            with self.subTest(path=p):
                r = self.client.get(p)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.mimetype, typ)
                self.assertIn('OpenAPI 3.1', r.get_data(as_text=True))
                self.assertIn('curl --fail-with-body', r.get_data(as_text=True))
                self.assertIn('application/problem+json', r.get_data(as_text=True))
                self.assertIn('authentication', r.get_data(as_text=True).lower())
        md = self.client.get('/api-docs', headers={'Accept': 'text/markdown'})
        self.assertEqual(md.status_code, 200)
        body = md.get_data(as_text=True)
        self.assertIn('```bash\ncurl --fail-with-body', body)
        examples = re.findall(r'```json\n(.*?)\n```', body, re.S)
        self.assertEqual(len(examples), 2)
        self.assertEqual(json.loads(examples[0]), EXAMPLE)
        self.assertEqual(json.loads(examples[1])['code'], 'api_route_not_found')
        self.assertNotIn('MCP server', body)
        self.assertNotIn('CLI tool', body)
        for path in ('/', '/api-docs'):
            self.assertIn('rel="api-catalog"', self.client.get(path).headers['Link'])
            self.assertIn('rel="service-desc"', self.client.get(path).headers['Link'])
        llms = self.client.get('/llms.txt').get_data(as_text=True)
        self.assertIn('https://itest.ng/openapi.json', llms)
        self.assertIn('https://itest.ng/.well-known/api-catalog', llms)
        self.assertEqual(self.client.get('/docs').status_code, 308)
        self.assertEqual(self.client.get('/docs', follow_redirects=True).status_code, 200)
        self.assertEqual(self.client.get('/docs', follow_redirects=True, headers={'Accept':'text/markdown'}).mimetype, 'text/markdown')


if __name__ == '__main__':
    unittest.main()
