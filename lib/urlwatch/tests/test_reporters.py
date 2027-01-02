import copy
import datetime
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from urlwatch.handler import JobState, Report
from urlwatch.jobs import UrlJob
from urlwatch.reporters import MailKiteReporter
from urlwatch.storage import DEFAULT_CONFIG


def make_report(mailkite_config):
    config = copy.deepcopy(DEFAULT_CONFIG)
    config['display']['unchanged'] = False
    config['report']['mailkite'].update(mailkite_config)
    return Report(SimpleNamespace(config_storage=SimpleNamespace(config=config)))


def make_job_state(verb='changed', old_data='old', new_data='new'):
    job = UrlJob(url='https://example.com/', name='Example')
    job_state = JobState(None, job)
    job_state.verb = verb
    job_state.old_data = old_data
    job_state.new_data = new_data
    job_state.timestamp = time.time() - 60
    job_state.current_timestamp = time.time()
    return job_state


def submit_reporter(report, job_states):
    reporter = MailKiteReporter(
        report,
        report.config['report']['mailkite'],
        job_states,
        datetime.timedelta(seconds=1),
        len(job_states),
    )
    return reporter.submit()


def make_response(status_code=200, json_data=None, content=b''):
    response = MagicMock()
    response.status_code = status_code
    response.ok = 200 <= status_code < 300
    response.content = content
    response.json.return_value = json_data
    return response


def test_mailkite_payload_and_auth():
    report = make_report({
        'enabled': True,
        'api_key': 'mk_test_key',
        'from_name': 'urlwatch',
        'from_mail': 'urlwatch@example.com',
        'to': ['one@example.com', 'two@example.com'],
        'subject': '{count} changes: {jobs}',
    })
    job_state = make_job_state()
    response = make_response(json_data={'id': 'msg_123', 'status': 'sent'})

    with patch('urlwatch.reporters.requests.post', return_value=response) as post:
        result = submit_reporter(report, [job_state])

    assert result is response
    post.assert_called_once()
    args, kwargs = post.call_args
    assert args == ('https://api.mailkite.dev/v1/send',)
    assert kwargs['headers'] == {'Authorization': 'Bearer mk_test_key'}
    payload = kwargs['json']
    assert payload['from'] == 'urlwatch <urlwatch@example.com>'
    assert payload['to'] == ['one@example.com', 'two@example.com']
    assert payload['subject'] == '1 changes: Example'
    assert 'CHANGED: Example' in payload['text']
    assert '<span class="verb">changed:</span>' in payload['html']
    assert 'Example' in payload['html']


def test_mailkite_from_without_name():
    report = make_report({
        'enabled': True,
        'api_key': 'mk_test_key',
        'from_name': '',
        'from_mail': 'urlwatch@example.com',
        'to': 'one@example.com',
        'subject': '{count} changes: {jobs}',
    })
    response = make_response(json_data={'id': 'msg_123', 'status': 'sent'})

    with patch('urlwatch.reporters.requests.post', return_value=response) as post:
        submit_reporter(report, [make_job_state()])

    assert post.call_args.kwargs['json']['from'] == 'urlwatch@example.com'
    assert post.call_args.kwargs['json']['to'] == 'one@example.com'


def test_mailkite_skips_without_changes():
    report = make_report({
        'enabled': True,
        'api_key': 'mk_test_key',
        'from_name': 'urlwatch',
        'from_mail': 'urlwatch@example.com',
        'to': 'one@example.com',
        'subject': '{count} changes: {jobs}',
    })

    with patch('urlwatch.reporters.requests.post') as post:
        result = submit_reporter(report, [make_job_state(verb='unchanged', old_data='same', new_data='same')])

    assert result is None
    post.assert_not_called()


def test_mailkite_handles_api_error():
    report = make_report({
        'enabled': True,
        'api_key': 'mk_test_key',
        'from_name': 'urlwatch',
        'from_mail': 'urlwatch@example.com',
        'to': 'one@example.com',
        'subject': '{count} changes: {jobs}',
    })
    response = make_response(status_code=401, json_data={'message': 'Invalid API key'})

    with patch('urlwatch.reporters.requests.post', return_value=response):
        result = submit_reporter(report, [make_job_state()])

    assert result is response
