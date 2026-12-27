import io
import json
import os
import re
import subprocess
import sys
import time
from unittest.mock import MagicMock

import pytest

from urlwatch import context_dev
from urlwatch.jobs import JobBase
from urlwatch.storage import UrlsYaml

URL = 'https://urlwatch.readthedocs.io/en/latest/'


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv('CONTEXT_DEV_API_KEY', 'fixture-value')
    monkeypatch.setattr(context_dev.socket, 'getaddrinfo', lambda *a, **kw: [(None,) * 4 + (('8.8.8.8', 443),)])
    connection = MagicMock()
    monkeypatch.setattr(context_dev.http.client, 'HTTPSConnection', connection)
    response = connection.return_value.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.length = 0
    response.getheader.return_value = 'identity'
    return connection, response


def page():
    return {'url': URL, 'markdown': {'requested': True, 'success': True, 'data': ' # Stable\n'}}


def test_native_request(transport):
    connection, response = transport
    response.read1 = io.BytesIO(json.dumps(page()).encode()).read1
    job = JobBase.unserialize({'context_url': URL})
    assert job.get_guid() != JobBase.unserialize({'url': URL}).get_guid()
    assert job.retrieve(None) == '# Stable'
    connection.assert_called_once_with('api.context.dev', timeout=45)
    method, endpoint, body, headers = connection.return_value.request.call_args.args
    assert (method, endpoint) == ('POST', '/v1/web/scrape')
    assert json.loads(body) == {'url': URL, 'formats': {'markdown': True}, 'sharedParams': {'mainContentOnly': True}, 'maxAgeMs': 0}
    assert headers['Authorization'] == 'Bearer fixture-value'
    assert 'fixture-value' not in repr(job.serialize())


@pytest.mark.parametrize('url', ['http://example.org/', 'https://user@example.org/', 'https://127.0.0.1/',
                                 'https://localhost/', URL + '?token=secret', URL + '#private', 'https://example.org:8080/'])
def test_invalid_destination(transport, url):
    with pytest.raises(ValueError, match='collection failed'):
        context_dev.collect(url)
    transport[0].assert_not_called()


def test_private_dns(transport, monkeypatch):
    monkeypatch.setattr(context_dev.socket, 'getaddrinfo', lambda *a, **kw: [(None,) * 4 + (('::1', 443),)])
    with pytest.raises(ValueError):
        context_dev.collect(URL)
    transport[0].assert_not_called()


def test_no_key(transport, monkeypatch):
    monkeypatch.delenv('CONTEXT_DEV_API_KEY')
    with pytest.raises(ValueError, match='Missing'):
        context_dev.collect(URL)
    transport[0].assert_not_called()


@pytest.mark.parametrize('changes', [{'isPartial': True}, {'url': URL + 'other'}, {'error': 'private'},
                                     {'markdown': None}, {'markdown': {'requested': True, 'success': False, 'data': 'bad'}}])
def test_bad_page(transport, changes):
    transport[1].read1 = io.BytesIO(json.dumps(page() | changes).encode()).read1
    with pytest.raises(ValueError, match='collection failed'):
        context_dev.collect(URL)


@pytest.mark.parametrize('status,body', [(302, b''), (429, b''), (200, b'invalid'), (200, b' ' * context_dev.MAX_BYTES + b'{}')])
def test_http_failure(transport, status, body):
    transport[1].status = status
    transport[1].read1 = io.BytesIO(body).read1
    with pytest.raises(ValueError, match='collection failed'):
        context_dev.collect(URL)
    assert transport[0].return_value.request.call_count == 1


def test_untrusted_job_file(tmp_path, monkeypatch):
    path = tmp_path / 'urls.yaml'
    path.write_text(f'context_url: {URL}\n---\nurl: {URL}\n')
    monkeypatch.setattr(UrlsYaml, 'shelljob_security_checks', lambda self: ['unsafe'])
    assert [job.__kind__ for job in UrlsYaml(str(path)).load_secure()] == ['url']


def test_cli_snapshots(tmp_path):
    urls = tmp_path / 'urls.yaml'
    urls.write_text(f'context_url: {URL}\nfilter:\n  - grepi: "^Clock:"\n---\ncontext_url: https://example.org/\nenabled: false\n')
    script = """
from urlwatch import cli, context_dev
import os, json
context_dev.check_destination = lambda url: None
context_dev.fetch = lambda url, key: json.loads(os.environ['PAGE'])
cli.main()
"""
    for index, expected in enumerate(['NEW', None, 'CHANGED', 'ERROR', 'ERROR', None]):
        if index:
            time.sleep(1.1)
        sample = page()
        sample['markdown']['data'] = ('original' if index < 2 else 'edited') + f'\nClock: {index}'
        if index == 3:
            sample.update(isPartial=True, markdown=dict(sample['markdown'], data='partial'))
        if index == 4:
            sample['markdown']['data'] = ' '
        env = dict(os.environ, HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path), CONTEXT_DEV_API_KEY='fixture-value', PAGE=json.dumps(sample))
        result = subprocess.run([sys.executable, '-c', script, '--urls', str(urls), '--cache', str(tmp_path / 'cache.db')],
                                env=env, capture_output=True, text=True, check=True, timeout=20)
        assert 'fixture-value' not in result.stdout + result.stderr
        assert re.findall(r'^\d+\. ([A-Z]+):', result.stdout, re.M) == ([expected] if expected else []), result.stdout


def test_disabled_manual_retrieval(transport):
    with pytest.raises(ValueError, match='disabled'):
        JobBase.unserialize({'context_url': URL, 'enabled': False}).retrieve(None)
    transport[0].assert_not_called()


def test_transport_exception_not_reported(transport):
    transport[0].return_value.request.side_effect = TimeoutError('fixture-value')
    with pytest.raises(ValueError) as caught:
        context_dev.collect(URL)
    assert caught.value.__context__ is None
    assert 'fixture-value' not in str(caught.value)


@pytest.mark.parametrize('change', [{'data': 'fixture-value'}, {'isTruncated': True}, {'data': '   '}])
def test_invalid_markdown(transport, change):
    sample = page()
    sample['markdown'].update(change)
    transport[1].read1 = io.BytesIO(json.dumps(sample).encode()).read1
    with pytest.raises(ValueError):
        context_dev.collect(URL)


def test_ordinary_job(transport, monkeypatch):
    import requests

    request = MagicMock()
    request.return_value.headers = {'Content-Type': 'text/html; charset=utf-8'}
    request.return_value.content = b'<p>Original HTML</p>'
    monkeypatch.setattr(requests, 'request', request)
    job = JobBase.unserialize({'url': URL})
    assert job.retrieve(MagicMock(etag=None, timestamp=None, tries=0)) == '<p>Original HTML</p>'
    assert request.call_args.kwargs['url'] == URL
    assert 'fixture-value' not in repr(request.call_args)
    transport[0].assert_not_called()


def test_string_false_does_not_charge(transport):
    job = JobBase.unserialize({'context_url': URL, 'enabled': 'false'})
    assert not job.is_enabled()
    with pytest.raises(ValueError, match='disabled'):
        job.retrieve(None)
    transport[0].assert_not_called()


@pytest.mark.parametrize('suffix', ['../other', './other', 'a' * 2049])
def test_ambiguous_or_long_path(transport, suffix):
    with pytest.raises(ValueError):
        context_dev.collect(URL + suffix)
    transport[0].assert_not_called()


def test_mixed_dns(transport, monkeypatch):
    answers = [(None,) * 4 + ((ip, 443),) for ip in ('8.8.8.8', '10.1.2.3')]
    monkeypatch.setattr(context_dev.socket, 'getaddrinfo', lambda *a, **kw: answers)
    with pytest.raises(ValueError):
        context_dev.collect(URL)
    transport[0].assert_not_called()


def test_late_eof(transport, monkeypatch):
    ticks = iter([0, 1, 56])
    monkeypatch.setattr(context_dev, 'time', MagicMock(monotonic=lambda: next(ticks)))
    transport[1].read1 = io.BytesIO(json.dumps(page()).encode()).read1
    with pytest.raises(ValueError):
        context_dev.collect(URL)


def test_declared_size(transport):
    transport[1].length = context_dev.MAX_BYTES + 1
    with pytest.raises(ValueError):
        context_dev.collect(URL)
    transport[1].read1.assert_not_called()


def test_report_only_consumed_credits(transport, caplog):
    sample = page() | {'key_metadata': {'credits_consumed': 1, 'credits_remaining': 34567}}
    transport[1].read1 = io.BytesIO(json.dumps(sample).encode()).read1
    with caplog.at_level('DEBUG', logger='urlwatch.context_dev'):
        assert context_dev.collect(URL) == '# Stable'
    assert 'credits consumed: 1' in caplog.text
    assert 'fixture-value' not in caplog.text
    assert '34567' not in caplog.text


def test_same_target_separate_history(tmp_path):
    from urlwatch.storage import CacheMiniDBStorage

    raw = JobBase.unserialize({'url': URL})
    rendered = JobBase.unserialize({'context_url': URL})
    cache = CacheMiniDBStorage(str(tmp_path / 'cache.db'))
    try:
        cache.save(raw, raw.get_guid(), '<h1>First</h1>', 100, 0, 'first')
        assert cache.load(rendered, rendered.get_guid())[0] is None
        cache.save(rendered, rendered.get_guid(), '# Second', 101, 0, None)
        assert cache.load(raw, raw.get_guid())[0] == '<h1>First</h1>'
        assert cache.load(rendered, rendered.get_guid())[0] == '# Second'
    finally:
        cache.close()
