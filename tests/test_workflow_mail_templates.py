from html.parser import HTMLParser

import pytest

from backend.workflow_mail_templates import render_payload


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == 'a':
            self.hrefs.append(dict(attrs)['href'])


PAYLOAD = {
    'plan_number': 'EX-14', 'plan_title': '示例月度补货',
    'market': 'GB', 'warehouse_name': '英国中心仓', 'warehouse_code': 'EX-UK',
    'period': '2030-03', 'row_count': 12, 'actor_name': '测试员',
    'version_no': 2, 'flagged_count': 3, 'approved_count': 12,
    'rejected_count': 12, 'reason': 'PRIVATE-REVIEW-NOTE',
}


@pytest.mark.parametrize('kind,status,action,decision_count', [
    ('SUBMITTED', '待领取复审', 'Open for review', None),
    ('RESUBMITTED', '已重新提交', 'Review revision', None),
    ('CLAIMED', '复审已领取', 'View plan', None),
    ('TRANSFERRED', '复审已转交给你', 'Continue review', None),
    ('RETURNED', '整单退回修改', 'Revise plan', 'Flagged for revision: 3'),
    ('APPROVED', '整单已通过', 'View quantities', 'Approved lines: 12'),
    ('REJECTED', '整单未通过', 'View outcome', 'Lines excluded: 12'),
])
def test_workflow_copies_share_the_event_facts(kind, status, action, decision_count):
    link = 'https://plans.example.invalid/review/?plan=EX-14&view=current'
    msg = render_payload(dict(PAYLOAD, kind=kind), link)
    for part in ('html', 'text'):
        for item in ('示例月度补货', 'EX-14', '英国中心仓', 'United Kingdom (UK)',
                     '2030-03', 'V2', '测试员', '12', status, action):
            assert item in msg[part]
        assert PAYLOAD['reason'] not in msg[part]
    assert status in msg['subject'] and PAYLOAD['plan_number'] in msg['subject']
    assert link in msg['text']
    dom = Links()
    dom.feed(msg['html'])
    assert dom.hrefs == [link, link]
    assert not {'img', 'script', 'iframe', 'link', 'form'} & set(dom.tags)
    for label in ('Flagged for revision', 'Approved lines', 'Lines excluded'):
        assert (label in msg['html']) == bool(decision_count and label in decision_count)
    if decision_count:
        assert decision_count in msg['text']


@pytest.mark.parametrize('link', [None, 'javascript:example()', 'https://name:pass@example.invalid',
                                  'https://e.invalid/\r\n', 'https://e.invalid\\redirect', '/relative'])
def test_unconfigured_or_invalid_plan_link_has_working_search_instructions(link):
    msg = render_payload(dict(PAYLOAD, kind='APPROVED'), link)
    dom = Links()
    dom.feed(msg['html'])
    assert dom.hrefs == []
    assert '按计划编号 EX-14 查找' in msg['html'] and 'search for EX-14' in msg['text']


def test_safe_rendering_of_user_entered_names_and_legacy_snapshots():
    payload = dict(PAYLOAD, kind='RETURNED', plan_title='A <img src=x>\nBcc: test',
                   actor_name='<script> & "')
    for key in ('version_no', 'flagged_count'):
        del payload[key]
    msg = render_payload(payload)
    assert 'A &lt;img src=x&gt; Bcc: test' in msg['html']
    assert '&lt;script&gt; &amp; &quot;' in msg['html']
    assert '\n' not in msg['subject']
    assert 'Version' not in msg['text'] and 'Flagged for revision' not in msg['text']
    assert '<img' not in msg['html'] and '<script' not in msg['html']
