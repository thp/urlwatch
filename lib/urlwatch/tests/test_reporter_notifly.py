import datetime
from unittest import mock

from urlwatch.reporters import NotiflyReporter
from urlwatch.storage import DEFAULT_CONFIG


class FakeJob:
    def pretty_name(self):
        return 'Example'

    def get_location(self):
        return 'https://example.org/'

    def location_is_url(self):
        return True


class FakeJobState:
    verb = 'changed'
    job = FakeJob()
    old_data = 'old'
    new_data = 'new'

    def is_new(self):
        return False

    def get_diff(self):
        return '-old\n+new'


class FakeReport:
    config = {'report': DEFAULT_CONFIG['report']}

    def get_filtered_job_states(self, job_states):
        return job_states


def make_reporter(job_states):
    config = dict(DEFAULT_CONFIG['report']['notifly'], enabled=True, api_key='key', workflow='wf', subscriber_id='sub')
    return NotiflyReporter(FakeReport(), config, job_states, datetime.timedelta(seconds=1), len(job_states))


def response(data):
    r = mock.Mock()
    r.json.return_value = {'data': data}
    return r


def test_notifly_triggers_one_workflow_per_job_state():
    with mock.patch('urlwatch.reporters.requests.post', return_value=response({'acknowledged': True, 'status': 'processed'})) as post:
        make_reporter([FakeJobState(), FakeJobState()]).submit()

    assert post.call_count == 2
    args, kwargs = post.call_args
    assert args[0] == 'https://api.notifly.io/v1/events/trigger'
    assert kwargs['headers'] == {'Authorization': 'ApiKey key'}
    assert kwargs['json'] == {
        'name': 'wf',
        'to': {'subscriberId': 'sub'},
        'payload': {
            'title': 'urlwatch CHANGED: Example',
            'body': '-old\n+new',
            'status': 'changed',
            'url': 'https://example.org/',
        },
    }


def test_notifly_logs_when_workflow_did_not_run():
    with mock.patch('urlwatch.reporters.requests.post', return_value=response({'acknowledged': False, 'status': 'no_workflow_active_steps_defined'})):
        with mock.patch('urlwatch.reporters.logger') as logger:
            make_reporter([FakeJobState()]).submit()

    assert logger.error.called


def test_notifly_keeps_going_after_a_failed_request():
    with mock.patch('urlwatch.reporters.requests.post', side_effect=[OSError('down'), response({'acknowledged': True, 'status': 'processed'})]) as post:
        with mock.patch('urlwatch.reporters.logger'):
            make_reporter([FakeJobState(), FakeJobState()]).submit()

    assert post.call_count == 2
