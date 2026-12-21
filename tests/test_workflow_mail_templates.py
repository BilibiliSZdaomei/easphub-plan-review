from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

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


def test_hungary_warehouse_in_both_mail_formats():
    msg = render_payload(dict(PAYLOAD, kind='SUBMITTED', market='HU',
                              warehouse_name='匈牙利中心仓', warehouse_code='HU_MAIN'), None)
    for part in ('html', 'text'):
        assert '匈牙利中心仓 (HU_MAIN)' in msg[part] and 'Hungary (HU)' in msg[part]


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


def test_mixed_result_actions_target_their_own_round_and_escape_reviewer_input():
    plan_id, review_id, draft_id = 'a'*32, 'b'*32, 'c'*32
    link = 'https://plans.example.invalid/review/?plan='+plan_id
    payload = dict(PAYLOAD, kind='RELEASE_RETURN', batch_id=plan_id, recipient_policy='submitter',
                   reviewed_version_id=review_id, reviewed_version_no=1, version_id=draft_id,
                   approved_count=9, flagged_count=3, released_total=9, row_count=12,
                   reviewed_count=12, pending_count=0, round_note='需看 <script> 的说明',
                   returned_preview=[dict(material_code='DEMO-001', material_name='配件 <img src=x>',
                                          reason='库存充足 & 来货已确认', reason_truncated=False)])
    msg = render_payload(payload, link)
    dom = Links()
    dom.feed(msg['html'])
    actions = {}
    for href in dom.hrefs:
        qs = parse_qs(urlsplit(href).query)
        assert qs['plan'] == [plan_id]
        if 'section' in qs:
            actions[qs['section'][0]] = qs['round'][0]
            assert href in msg['text']
    assert actions == {'released':review_id, 'returned':draft_id}
    assert all(str(n) in msg['subject'] for n in [9, 3])
    for text in (msg['html'], msg['text']):
        assert 'DEMO-001' in text and '来货已确认' in text
        assert PAYLOAD['reason'] not in text
    assert not {'img','script','iframe','form'} & set(dom.tags)
    assert '&lt;script&gt;' in msg['html'] and '&amp;' in msg['html']
    assert '<script>' in msg['text'] and '库存充足 & 来货已确认' in msg['text']


def test_legacy_mixed_mail_does_not_invent_round_links_or_examples():
    link = 'https://plans.example.invalid/review/?plan='+'a'*32
    msg = render_payload(dict(PAYLOAD, kind='RELEASE_RETURN', approved_count=9, flagged_count=3), link)
    dom = Links()
    dom.feed(msg['html'])
    assert dom.hrefs and all(href == link for href in dom.hrefs)
    for body in (msg['text'], msg['html']):
        assert PAYLOAD['reason'] not in body
        assert all(x not in body for x in ('None', 'undefined', 'DEMO-001'))


@pytest.mark.parametrize('kind,cumulative,subject,clarification', [
    ('APPROVED',18,'本轮放行 2 行','此前放行的 16 行已在前次清单中'),
    ('REJECTED',16,'本轮 2 行不执行','此前已放行的 16 行仍可按原清单备料'),
])
def test_later_results_do_not_instruct_the_planner_to_reorder_or_revoke_earlier_lines(kind,cumulative,subject,clarification):
    msg = render_payload(dict(PAYLOAD, kind=kind, row_count=2, version_no=2,
                              approved_count=2 if kind=='APPROVED' else 0, rejected_count=2,
                              reviewed_version_no=2, released_total=cumulative, recipient_policy='submitter'))
    assert subject in msg['subject']
    for part in (msg['text'], msg['html']):
        assert clarification in part
        if kind == 'REJECTED':
            assert '本轮不会生成修改草稿' in part


def test_supervisor_summary_omits_notes_even_when_older_producer_supplies_them():
    msg = render_payload(dict(PAYLOAD, kind='RELEASE_RETURN', approved_count=9, flagged_count=3,
                              recipient_policy='reviewer', round_note='private-round-note',
                              returned_preview=[dict(material_code='private-line',material_name='part',
                                                     reason='private-note',reason_truncated=False)]))
    for body in (msg['subject'], msg['html'], msg['text']):
        assert all(fragment not in body for fragment in ('private-round-note','private-line','private-note'))
