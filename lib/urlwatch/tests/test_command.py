from unittest.mock import MagicMock, patch

import pytest

from urlwatch.command import UrlwatchCommand


@pytest.mark.parametrize('updates,expected,unexpected,exit_code', [
    # Normal case: channel_post skipped, private message included
    ([
        {'update_id': 1, 'channel_post': {'chat': {'id': -1001, 'type': 'channel', 'title': 'Chan'}}},
        {'update_id': 2, 'message': {'chat': {'id': 123, 'type': 'private', 'first_name': 'Alice'}}},
    ], ['123', 'Alice'], ['-1001', 'Chan'], 0),
    # inline_query skipped, private message included
    ([
        {'update_id': 1, 'inline_query': {'id': 'abc', 'query': 'test'}},
        {'update_id': 2, 'message': {'chat': {'id': 456, 'type': 'private', 'first_name': 'Bob'}}},
    ], ['456', 'Bob'], ['inline_query'], 0),
    # No valid chats -> exit code 1
    ([
        {'update_id': 1, 'channel_post': {'chat': {'id': -1001, 'type': 'channel', 'title': 'Chan'}}},
    ], ['No chats found'], ['-1001', 'Chan'], 1),
    # Empty updates -> exit code 1
    ([], ['No chats found'], [], 1),
])
def test_check_telegram_chats(updates, expected, unexpected, exit_code, capsys):
    with patch('urlwatch.command.requests.get') as mock_get:
        mock_get.side_effect = [
            MagicMock(json=lambda: {'ok': True, 'result': {'username': 'bot'}}),
            MagicMock(json=lambda: {'ok': True, 'result': updates}),
        ]
        config = {'report': {'telegram': {'bot_token': 'x', 'chat_id': []}}}
        watcher = MagicMock(config_storage=MagicMock(config=config), urlwatch_config=MagicMock(telegram_chats=True))

        command = UrlwatchCommand(watcher)
        with pytest.raises(SystemExit) as exc:
            command.check_telegram_chats()

    assert exc.value.code == exit_code
    out = capsys.readouterr().out
    for s in expected:
        assert s in out
    for s in unexpected:
        assert s not in out
