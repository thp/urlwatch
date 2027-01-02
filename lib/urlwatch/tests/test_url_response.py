from types import SimpleNamespace

import pytest
import requests

from urlwatch.jobs import JobBase, NotModifiedError


@pytest.fixture
def state():
    return SimpleNamespace(etag='"old"', timestamp=None, tries=0)


@pytest.fixture
def response(monkeypatch):
    result = requests.Response()
    result._content = b'body'
    result.headers['ETag'] = '"new"'
    monkeypatch.setattr('urlwatch.jobs.requests.request', lambda **kwargs: result)
    return result


def url_job(**options):
    return JobBase.unserialize({'url': 'https://example.invalid/', **options})


@pytest.mark.parametrize('status, options', [
    (200, {}),
    (200, {'allow_http_response_codes': 404}),
    (404, {'allow_http_response_codes': 404, 'ignore_http_error_codes': 404}),
    (404, {'allow_http_response_codes': '404'}),
    (410, {'allow_http_response_codes': ' 4XX '}),
    (503, {'allow_http_response_codes': [' 5Xx ']}),
    (403, {'allow_http_response_codes': '4xx'}),
    (503, {'allow_http_response_codes': [404, '5xx']}),
    (502, {'allow_http_response_codes': '404, 502'}),
])
def test_response_body(response, state, status, options):
    response.status_code = status
    assert url_job(**options).retrieve(state) == 'body'
    assert state.etag == '"new"'


@pytest.mark.parametrize('options, ignored', [
    ({}, False),
    ({'allow_http_response_codes': 403}, False),
    ({'allow_http_response_codes': '5xx'}, False),
    ({'allow_http_response_codes': '4040, 40x, 4x, 04xx'}, False),
    ({'allow_http_response_codes': '  , '}, False),
    ({'allow_http_response_codes': {'404': True}}, False),
    ({'allow_http_response_codes': [None, '4x', 405]}, False),
    ({'allow_http_response_codes': '5xx', 'ignore_http_error_codes': '4xx'}, True),
    ({'ignore_http_error_codes': 404}, True),
])
def test_http_error(response, state, options, ignored):
    response.status_code = 404
    job = url_job(**options)
    with pytest.raises(requests.HTTPError) as error:
        job.retrieve(state)
    assert job.should_ignore_error(error.value) is ignored
    assert state.etag == '"old"'


def test_not_modified(response, state):
    response.status_code = 304
    with pytest.raises(NotModifiedError):
        url_job(allow_http_response_codes=304).retrieve(state)
    assert state.etag == '"old"'


def test_transport_error(monkeypatch, state):
    def timeout(**kwargs):
        raise requests.Timeout()

    monkeypatch.setattr('urlwatch.jobs.requests.request', timeout)
    with pytest.raises(requests.Timeout):
        url_job(allow_http_response_codes='5xx').retrieve(state)
    assert state.etag == '"old"'


@pytest.mark.parametrize('status, allowed', [(404, '404'), (503, '5xx')])
def test_allowed_error_body(response, state, status, allowed):
    response.status_code = status
    job = JobBase.unserialize({'kind': 'url', 'url': 'https://example.invalid/', 'allow_http_response_codes': allowed})
    assert job.retrieve(state) == 'body'


def test_response_encoding_and_bytes(response, state, monkeypatch):
    response.status_code = 404
    response._content = b'\x80'
    job = url_job(allow_http_response_codes=404, encoding='cp1252')
    assert job.retrieve(state) == '\u20ac'
    monkeypatch.setattr('urlwatch.jobs.FilterBase.filter_chain_needs_bytes', lambda filters: True)
    assert job.retrieve(state) == b'\x80'
