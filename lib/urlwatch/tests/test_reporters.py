from copy import deepcopy
from types import SimpleNamespace

import pytest

from urlwatch.handler import JobState, Report
from urlwatch.jobs import UrlJob
from urlwatch.reporters import ReporterBase
from urlwatch.storage import DEFAULT_CONFIG


@pytest.mark.parametrize('name, options, text, html, expected', [
    ('email', {'html': True}, False, True, [1, 1]),
    ('email', {'html': False}, False, True, [2]),
    ('email', {'html': True}, True, False, [1, 1]),
    ('stdout', {'separate': True}, False, False, [1, 1]),
    ('mailgun', {}, False, True, [1, 1]),
    ('email', {'separate': True}, False, False, [1, 1]),
    ('email', {'separate': False, 'html': True}, True, True, [2]),
])
def test_separate_reports(monkeypatch, name, options, text, html, expected):
    config = deepcopy(DEFAULT_CONFIG)
    config['report'][name].update(enabled=True, **options)
    config['report']['text']['separate'] = text
    config['report']['html']['separate'] = html
    report = Report(SimpleNamespace(config_storage=SimpleNamespace(config=config)))
    for index in range(2):
        report.new(JobState(None, UrlJob(url=f'https://example.org/{index}')))

    sizes = []
    monkeypatch.setattr(ReporterBase.__subclasses__[name], 'submit',
                        lambda reporter: sizes.append(len(reporter.job_states)))
    report.finish_one(name)

    assert sizes == expected
    assert [state.reported_count for state in report.job_states] == [1, 1]
