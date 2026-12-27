from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from urlwatch.handler import JobState, Report
from urlwatch.jobs import UrlJob
from urlwatch.storage import YamlConfigStorage


@pytest.fixture
def setup_report(monkeypatch):
    report = Report(SimpleNamespace(config_storage=YamlConfigStorage(None)))
    report.config['report']['wxpusher']['enabled'] = True
    monkeypatch.setenv('WXPUSHER_SPT', 'SPT_example')
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {'code': 1000, 'data': [{'code': 1000}]}
    monkeypatch.setattr(requests, 'post', post)
    return report, post


def job(name=None, tags=()):
    state = JobState(None, UrlJob(name=name, url='https://example.org/private', tags=tags))
    state.old_data = 'old'
    state.new_data = 'updated'
    return state


def test_counts_and_filters(setup_report):
    report, post = setup_report
    report.config['report']['wxpusher']['tags'] = ['work']
    report.changed(job('Private name', ['work']))
    report.new(job('Personal', ['home']))
    report.unchanged(job('Hidden', ['work']))
    report.error(job(tags=['work']))
    report.finish_one('wxpusher')
    post.assert_called_once_with(
        'https://wxpusher.zjiecode.com/api/send/message/simple-push',
        json={'spt': 'SPT_example', 'content': 'urlwatch: 1 changed, 1 error', 'contentType': 1},
        allow_redirects=False,
        timeout=10,
    )


def test_names_and_separate_reports(setup_report, monkeypatch):
    report, post = setup_report
    monkeypatch.setenv('OTHER_SPT', 'SPT_other')
    report.config['report']['wxpusher'].update(mode='names', spt_env='OTHER_SPT')
    report.config['report']['text']['separate'] = True
    report.changed(job('更新'))
    report.new(job())
    report.finish_one('wxpusher')
    assert [call.kwargs['json'] for call in post.call_args_list] == [
        {'spt': 'SPT_other', 'content': 'urlwatch: 1 changed\nCHANGED: 更新', 'contentType': 1},
        {'spt': 'SPT_other', 'content': 'urlwatch: 1 new', 'contentType': 1},
    ]


def test_text_report(setup_report):
    report, post = setup_report
    report.config['report']['wxpusher']['mode'] = 'text'
    report.changed(job())
    report.finish_one('wxpusher')
    body = post.call_args.kwargs['json']['content']
    assert 'https://example.org/private' in body
    assert '-old' in body and '+updated' in body


def test_truncate_once(setup_report):
    report, post = setup_report
    report.config['report']['wxpusher']['mode'] = 'names'
    report.new(job('長' * 2500))
    report.finish_one('wxpusher')
    post.assert_called_once()
    content = post.call_args.kwargs['json']['content']
    assert len(content) == 2000 and content.endswith('長…')


def test_no_visible_jobs(setup_report, monkeypatch):
    report, post = setup_report
    monkeypatch.delenv('WXPUSHER_SPT')
    report.unchanged(job())
    report.finish_one('wxpusher')
    post.assert_not_called()


@pytest.mark.parametrize('mode,token', [('unknown', 'SPT_example'), ('names', ''), ('text', 'SPT_one,SPT_two')])
def test_configuration_errors(setup_report, monkeypatch, mode, token, caplog):
    report, post = setup_report
    report.config['report']['wxpusher']['mode'] = mode
    monkeypatch.setenv('WXPUSHER_SPT', token)
    report.changed(job())
    report.finish_one('wxpusher')
    assert 'WxPusher' in caplog.text
    post.assert_not_called()


@pytest.mark.parametrize('status,result', [
    (302, {'code': 1000, 'data': [{'code': 1000}]}),
    (200, {'code': 1001, 'msg': 'SPT_example'}),
    (200, {'code': 1000, 'success': False, 'data': [{'code': 1000}]}),
    (200, {'code': 1000, 'data': [{'code': 1001}]}),
    (200, {'code': 1000, 'data': [{'code': 1000, 'success': False}]}),
    (200, {'code': 1000, 'data': [{'code': 1000}] * 2}),
    (200, {'code': 1000, 'data': []}),
    (200, {'code': 1000, 'data': [{'code': '1000'}]}),
    (200, None),
    (200, ValueError('SPT_example')),
    (200, requests.Timeout('SPT_example')),
])
def test_rejected_or_malformed_reply(setup_report, status, result, caplog):
    report, post = setup_report
    report.changed(job())
    post.return_value.status_code = status
    if isinstance(result, requests.Timeout):
        post.side_effect = result
    elif isinstance(result, ValueError):
        post.return_value.json.side_effect = result
    else:
        post.return_value.json.return_value = result
    report.finish_one('wxpusher')
    assert 'WxPusher' in caplog.text
    assert 'SPT_example' not in caplog.text
    post.assert_called_once()


def test_failure_does_not_block_next_recipient(setup_report, monkeypatch, caplog):
    report, post = setup_report
    report.config['report']['wxpusher'] = [
        {'enabled': True},
        {'enabled': True, 'spt_env': 'OTHER_SPT'},
    ]
    monkeypatch.setenv('OTHER_SPT', 'SPT_other')
    post.side_effect = [requests.Timeout('SPT_example'), post.return_value]
    report.new(job())
    report.finish_one('wxpusher')
    assert [call.kwargs['json']['spt'] for call in post.call_args_list] == ['SPT_example', 'SPT_other']
    assert sum('WxPusher request failed' in message for message in caplog.messages) == 1
    assert 'SPT_example' not in caplog.text
