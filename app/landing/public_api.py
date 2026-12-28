"""Read-only public taxonomy discovery; application and student APIs remain private."""
from http import HTTPStatus
from flask import jsonify

ORIGIN = 'https://itest.ng'
TAXONOMY_PATH = '/api/taxonomy/overview'
API_DOCS = ORIGIN + '/api-docs'
OPENAPI_URL = ORIGIN + '/openapi.json'
CATALOG_URL = ORIGIN + '/.well-known/api-catalog'

# A reduced excerpt from the public taxonomy response verified on 2026-12-28.
# Names, IDs and question counts are examples only; always retrieve current data.
EXAMPLE = {
    'categories': [{
        'id': 3, 'code': 'JUPEB', 'name': 'JUPEB',
        'description': 'Joint Universities Preliminary Examinations Board (A-Level)',
    }],
    'sessions': [{'id': 2, 'name': '2026/2027', 'is_current': True}],
    'subjects': [{
        'id': 3, 'category_id': 3, 'code': 'MTH', 'name': 'Mathematics',
        'catalog_key': 'jupeb-mathematics',
        'description': 'Pure mathematics, algebra, calculus, trigonometry, and coordinate geometry.',
        'accent_color': '#5521B5',
        'topics': [{
            'id': 30, 'name': 'Complex Numbers',
            'slug': 'complex-numbers', 'published_questions': 3,
        }],
    }],
}
CURL_EXAMPLE = 'curl --fail-with-body -H "Accept: application/json" https://itest.ng/api/taxonomy/overview'


def _property(kind, description, **kwargs):
    return {'type': kind, 'description': description, **kwargs}


def _object(description, properties):
    return {'type': 'object', 'description': description, 'required': list(properties),
            'properties': properties}


def _array(name, description):
    return {'type': 'array', 'items': {'$ref': '#/components/schemas/' + name},
            'description': description}


def problem_payload(status, code, detail, resolution):
    """RFC 9457 problem details with stable code and actionable resolution extension."""
    return {
        'type': 'about:blank',
        'title': HTTPStatus(status).phrase,
        'status': status,
        'code': code,
        'detail': detail,
        'resolution': resolution,
    }


ERRORS = {
    404: ('api_route_not_found', 'That API route was not found.',
          'Consult https://itest.ng/api-docs or https://itest.ng/openapi.json for public operations.'),
    405: ('method_not_allowed', 'This public taxonomy endpoint only supports retrieval.',
          'Use GET /api/taxonomy/overview with Accept: application/json.'),
    503: ('taxonomy_temporarily_unavailable', 'The current exam taxonomy could not be loaded.',
          'Retry after the Retry-After interval; if it persists, contact iTEST support.'),
}


def api_problem(status, **headers):
    code, detail, resolution = ERRORS[status]
    response = jsonify(problem_payload(status, code, detail, resolution))
    response.status_code = status
    response.content_type = 'application/problem+json'
    response.headers['Cache-Control'] = 'no-store'
    response.headers.update(headers)
    return response


def _problem_response(status):
    code, detail, resolution = ERRORS[status]
    result = {
        'description': detail,
        'content': {
            'application/problem+json': {
                'schema': {'$ref': '#/components/schemas/Problem'},
                'example': problem_payload(status, code, detail, resolution),
            }
        },
    }
    if status == 503:
        result['headers'] = {'Retry-After': {
            'description': 'Minimum number of seconds to wait before retrying.',
            'schema': {'type': 'integer', 'minimum': 0},
        }}
    return result


def openapi_document():
    # OAS 3.1 uses JSON Schema type unions for fields actually nullable in the database.
    number = lambda description: _property('integer', description)
    string = lambda description: _property('string', description)
    optional_string = lambda description: _property(['string', 'null'], description)
    return {
        'openapi': '3.1.0',
        'info': {
            'title': 'iTEST Public Exam Taxonomy API',
            'version': '1.0.0',
            'description': ('Read-only public reference data for JUPEB and IJMB exam preparation. '
                            'No authentication is required. No student, assessment, question, answer, '
                            'payment, or protected eBook data is exposed by this operation.'),
            'contact': {'name': 'iTEST student support', 'email': 'support@iglobalseducationalservices.org',
                        'url': ORIGIN + '/contact'},
        },
        'servers': [{'url': ORIGIN, 'description': 'iTEST production'}],
        'externalDocs': {'description': 'iTEST API docs and examples', 'url': API_DOCS},
        'security': [],
        'paths': {
            TAXONOMY_PATH: {
                'get': {
                    'operationId': 'getExamTaxonomyOverview',
                    'summary': 'Get active exam taxonomy',
                    'description': ('Read the active categories, academic sessions, subjects and nested topics. '
                                    'Published question counts are aggregate metadata only. '
                                    'IDs and counts are dynamic, so clients should not hard-code them.'),
                    'security': [],
                    'responses': {
                        '200': {
                            'description': 'Current taxonomy data. Arrays may be empty.',
                            'content': {'application/json': {
                                'schema': {'$ref': '#/components/schemas/TaxonomyOverview'},
                                'example': EXAMPLE,
                            }},
                        },
                        '503': _problem_response(503),
                    },
                }
            },
        },
        'components': {'schemas': {
            'TaxonomyOverview': _object('Current public exam reference catalog.', {
                'categories': _array('Category', 'Active exam categories.'),
                'sessions': _array('AcademicSession', 'Active academic sessions.'),
                'subjects': _array('Subject', 'Active subjects and their active topics.'),
            }),
            'Category': _object('An active exam category.', {
                'id': number('Category identifier.'),
                'code': string('Exam category code, such as JUPEB or IJMB.'),
                'name': string('Human-readable category name.'),
                'description': optional_string('Category description, when available.'),
            }),
            'AcademicSession': _object('An active academic session.', {
                'id': number('Session identifier.'),
                'name': string('Academic session name.'),
                'is_current': _property('boolean', 'Whether it is the current academic session.'),
            }),
            'Subject': _object('An active subject in a category.', {
                'id': number('Subject identifier.'),
                'category_id': number('Related exam category identifier.'),
                'code': string('Subject code in the category.'),
                'name': string('Human-readable subject name.'),
                'catalog_key': optional_string('IES-aligned catalog key, when available.'),
                'description': optional_string('Subject description, when available.'),
                'accent_color': optional_string('Presentation accent color, when available.'),
                'topics': _array('Topic', 'Active topics for the subject.'),
            }),
            'Topic': _object('An active syllabus topic.', {
                'id': number('Topic identifier.'),
                'name': string('Human-readable topic name.'),
                'slug': string('Topic slug within its subject.'),
                'published_questions': _property('integer', 'Aggregate published question count only.', minimum=0),
            }),
            'Problem': _object('RFC 9457 problem details returned for taxonomy errors.', {
                'type': _property('string', 'Problem type URI reference.', format='uri-reference'),
                'title': string('HTTP status reason.'),
                'status': number('HTTP status code.'),
                'code': string('Stable machine-readable error code.'),
                'detail': string('Human-readable error description.'),
                'resolution': string('Suggested next step.'),
            }),
        }},
    }


def api_catalog():
    """Linkset using the RFC 9727 profile and RFC 8631 service link relations."""
    return {'linkset': [{
        'anchor': ORIGIN + TAXONOMY_PATH,
        'service-desc': [{'href': OPENAPI_URL, 'type': 'application/json'}],
        'service-doc': [{'href': API_DOCS, 'type': 'text/html'},
                        {'href': API_DOCS + '.md', 'type': 'text/markdown'}],
    }]}
