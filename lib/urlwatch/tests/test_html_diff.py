import pytest

from urlwatch.reporters import HtmlReporter


def diff_to_html(diff, **kwargs):
    return '\n'.join(HtmlReporter(None, None, [], None, 0)._diff_to_html(diff, **kwargs))


@pytest.mark.parametrize('diff, expected', [
    (' <b>"a"</b> &amp;', ' &lt;b&gt;&quot;a&quot;&lt;/b&gt; &amp;amp;'),
    ('+<i>', '<span class="unified_add">+&lt;i&gt;</span>'),
    ('<b> {+<i>+}', '&lt;b&gt; <span class="diff_add">{+&lt;i&gt;+}</span>'),
    ('- [-<i>-]', '<span class="unified_sub">- <span class="diff_sub">[-&lt;i&gt;-]</span></span>'),
])
def test_unified_escapes_whole_diff_once(diff, expected):
    assert diff_to_html(diff, escape_html=True) == f'<span class="unified_nor">{expected}</span>'


def test_unified_unescaped_keeps_html():
    assert diff_to_html(' <b>\n+<i>') == '<span class="unified_nor"> <b>\n<span class="unified_add">+<i></span></span>'
