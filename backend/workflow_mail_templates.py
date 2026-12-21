"""Bilingual transactional email rendered from a workflow event snapshot."""
from datetime import datetime, timezone
from html import escape
import re
from typing import NamedTuple
from urllib.parse import parse_qsl, urlencode, urlsplit

from .mail_overview import fact_strip, line_count, progress_label, release_totals, revision_summary, summary_facts


SENDER_NAME = 'EASPhub 计划审核'


class EventCopy(NamedTuple):
    status: str
    english_status: str
    chinese: str
    english: str
    action: str
    color: str = '#255aab'
    tint: str = '#eaf1fc'


EVENT_COPY = {
    'SUBMITTED': EventCopy(
        '待领取复审', 'Ready for review',
        '{actor} 提交了补货计划，请领取后开始复审。',
        '{actor} submitted the plan. Claim it to start reviewing.',
        '打开计划领取 / Open for review',
    ),
    'RESUBMITTED': EventCopy(
        '已重新提交', 'Revised plan ready',
        '{actor} 已提交修改后的计划。请领取新版本，复核上轮退回的物料。',
        '{actor} resubmitted the plan. Claim the new version and check the lines returned for changes.',
        '复审新版本 / Review revision',
    ),
    'REVIEW_NUDGE': EventCopy(
        '计划员催单', 'Planner reminder',
        '{actor} 提醒你处理这份补货计划，请查看当前复审进度。',
        '{actor} asks you to follow up on this plan. Please check the current review status.',
        '查看复审 / Review plan',
    ),
    'UNCLAIMED_24H': EventCopy(
        '待领取已满 24 小时', 'Unclaimed for 24 hours',
        '本轮提交已满 24 小时，仍待领取。请本仓一位复审员领取，其余同事无需重复处理。',
        'Unclaimed for at least 24 hours. Only one warehouse reviewer needs to claim it.',
        '打开计划领取 / Claim review',
    ),
    'IDLE_48H': EventCopy(
        '复审已停留 48 小时', 'Idle for 48 hours',
        '本轮已有 48 小时没有复审操作，请继续处理剩余物料。',
        'Your plan has had no review activity for 48 hours. Please resume the review.',
        '继续复审 / Continue review',
    ),
    'CLAIMED': EventCopy(
        '复审已领取', 'Review claimed',
        '{actor} 已领取这份计划并负责本轮复审，你无需再领取。',
        '{actor} is reviewing this plan. No action is needed from you.',
        '查看计划 / View plan', '#465368', '#edf0f5',
    ),
    'TRANSFERRED': EventCopy(
        '复审已转交给你', 'Review handed over',
        '{actor} 将这份计划转交给你，之前的复审决定已保留。',
        '{actor} handed the review to you. Previous decisions are saved in the handover record.',
        '继续复审 / Continue review',
    ),
    'RELEASE_RETURN': EventCopy(
        '已放行部分物料', 'Approved lines released',
        '{actor} 已完成本轮复审。',
        '{actor} completed this review round.',
        '查看备料清单和退回行 / Open plan',
    ),
    'RETURNED': EventCopy(
        '整单退回修改', 'Changes requested',
        '{actor} 已退回整份计划，本轮放行 0 行。请在新草稿中核对复审意见，修改后重新提交。',
        '{actor} returned the whole plan. No lines were released this round. Check the feedback in the new draft, revise and resubmit.',
        '查看并修改 / Revise plan', '#8a510c', '#fff2d9',
    ),
    'APPROVED': EventCopy(
        '整单已通过', 'Plan approved',
        '{actor} 已核准整份计划。计划员可按最终核准的海运、空运数量安排补货。',
        '{actor} approved the plan. The planner can arrange replenishment using the final sea and air quantities.',
        '查看核准数量 / View quantities', '#216444', '#e7f4ec',
    ),
    'REJECTED': EventCopy(
        '整单未通过', 'Plan declined',
        '{actor} 已结案，本版物料全部不执行。本轮不会生成修改草稿，可在计划中查看逐行决定。',
        '{actor} closed this review. No lines in this version will proceed, and no revision draft was created. See the plan for the individual decisions.',
        '查看复审结果 / View outcome', '#93393b', '#fae9ea',
    ),
}
COUNTRIES = {
    'NL': 'Netherlands', 'UK': 'United Kingdom', 'DE': 'Germany', 'IT': 'Italy',
    'FR': 'France', 'ES': 'Spain', 'PL': 'Poland', 'CH': 'Switzerland',
    'SE': 'Sweden', 'UZ': 'Uzbekistan', 'HU': 'Hungary',
}


def _one_line(value):
    text = ''.join(char if char.isprintable() else ' ' for char in str(value or ''))
    return ' '.join(text.split()) or '—'


def _plan_link(url):
    if not isinstance(url, str) or not url or any(c.isspace() or not c.isprintable() or c == '\\' for c in url):
        return None
    try:
        parsed = urlsplit(url)
        if (parsed.scheme in ('http', 'https') and parsed.hostname and parsed.port != 0
                and parsed.username is None and parsed.password is None):
            return url
    except ValueError:
        pass
    return None


def _section_link(link, section, version_id):
    if not link or not isinstance(version_id, str) or not re.fullmatch('[a-f0-9]{32}', version_id):
        return None
    parts = urlsplit(link)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in ('section', 'round')]
    return parts._replace(query=urlencode(query + [('section', section), ('round', version_id)])).geturl()


class Action(NamedTuple):
    label: str
    url: str


class ReleaseCard(NamedTuple):
    title: str
    explanation: str
    action: Action | None
    color: str
    tint: str


def _count(value, limit=None):
    if type(value) is int and value >= 0 and (limit is None or value <= limit):
        return value
    return None


def _version_label(value):
    return f'V{value}' if type(value) is int and value > 0 else ''


def _event_time(value):
    if isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value)
            if moment.tzinfo:
                return moment.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        except (ValueError, OverflowError):
            pass
    return ''


def _excerpt(value, limit):
    text = ' '.join(_one_line(line) for line in str(value or '').splitlines() if line.strip())
    if len(text) > limit:
        return text[:limit - 1].rstrip() + '…'
    return text


def _previews(payload, total):
    rows = payload.get('returned_preview')
    if not isinstance(rows, list) or total is None:
        return []
    previews = []
    for row in rows[:min(total, 5)]:
        if not isinstance(row, dict):
            continue
        code = _excerpt(row.get('material_code'), 72)
        if not code:
            continue
        name = _excerpt(row.get('material_name'), 80)
        reason = _excerpt(row.get('reason'), 160)
        if reason and row.get('reason_truncated') and not reason.endswith('…'):
            reason += '…'
        previews.append((code, name, reason or '未填原因 / No reason provided'))
    return previews


def _button(action):
    return f'''<table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td bgcolor="#366bb9" style="border-radius:6px;mso-padding-alt:10px 15px">
<a href="{escape(action.url, quote=True)}" style="display:inline-block;padding:10px 15px;border-radius:6px;color:#ffffff;font-weight:bold;text-decoration:none;font-size:14px">{escape(action.label)}</a>
</td></tr></table>'''


def _html(copy, title, number, summary, chinese, english, cards, previews, preview_label, note,
          details, action, link, fallback, facts, progress, preheader):
    card_rows = []
    for card in cards:
        read_more = ''
        if card.action:
            read_more = (f'<p style="margin:8px 0 0"><a href="{escape(card.action.url, quote=True)}" '
                         f'style="color:{card.color};font-weight:bold;text-decoration:underline">{escape(card.action.label)}</a></p>')
        card_rows.append(f'''<tr><td style="padding:0 0 8px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
<td bgcolor="{card.tint}" style="padding:12px 14px;border-left:3px solid {card.color};font-size:14px;line-height:21px">
<strong style="color:{card.color};font-size:16px">{escape(card.title)}</strong>
<p style="margin:3px 0 0">{escape(card.explanation)}</p>{read_more}
</td></tr></table></td></tr>''')
    cards_html = '<table role="presentation" width="100%" cellpadding="0" cellspacing="0">' + ''.join(card_rows) + '</table>' if cards else ''
    preview_html = ''
    if previews:
        row_html = []
        for code, name, reason in previews:
            row_html.append(f'''<tr><td style="padding:8px 0;border-top:1px solid #e7eaf0;line-height:20px;word-break:break-word">
<strong>{escape(code)}</strong> {escape(name)}<br><span style="color:#4e5663">{escape(reason)}</span></td></tr>''')
        preview_html = (f'<h2 style="font-size:15px;margin:17px 0 7px">{escape(preview_label)}</h2>'
                        f'<table cellpadding="0" cellspacing="0" width="100%" style="font-size:13px">{"".join(row_html)}</table>')
    note_html = (f'<p style="font-size:14px;line-height:21px;margin:12px 0;word-break:break-word">'
                 f'<strong>整单备注 / Review note</strong><br>{escape(note)}</p>') if note else ''
    rows = ''.join(
        f'<tr><th scope="row" align="left" style="padding:6px 8px 6px 0;font-size:12px;'
        f'color:#586272;vertical-align:top;font-weight:normal">{escape(label)}</th>'
        f'<td align="right" style="padding:6px 0;font-size:13px;word-break:break-word">{escape(str(value))}</td></tr>'
        for label, value in details
    )
    if link:
        footer = f'<a style="color:#366bb9;font-size:12px" href="{escape(link, quote=True)}">在平台查看计划 / View plan in EASPhub</a>'
    else:
        footer = f'<span style="font-size:12px;color:#525967">{escape(fallback)}</span>'
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(summary)} · {escape(title)}</title></head>
<body style="margin:0;padding:0;background:#f4f5f8;color:#20242c;font-family:Arial,'Microsoft YaHei',sans-serif">
<div style="display:none;font-size:1px;line-height:1px;max-height:0;overflow:hidden;mso-hide:all">{escape(preheader)}</div>
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" bgcolor="#f4f5f8"><tr><td align="center" style="padding:18px 10px">
<!--[if mso]><table role="presentation" width="580" cellpadding="0" cellspacing="0"><tr><td><![endif]-->
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" bgcolor="#ffffff" style="max-width:580px;border:1px solid #dde1e8;border-radius:12px;table-layout:fixed">
<tr><td style="padding:16px 22px;border-bottom:1px solid #e6e9ef"><table width="100%" role="presentation"><tr>
<td style="font-size:23px;color:#24272d;letter-spacing:-1px"><strong>EASP</strong>hub</td>
<td align="right" style="font-size:12px;color:#586272">计划审核 / Plan review</td></tr></table></td></tr>
<tr><td style="padding:20px 22px;overflow-wrap:anywhere;word-break:break-word"><p style="margin:0;color:{copy.color};font-size:13px;font-weight:bold">{escape(copy.status)} · <span lang="en">{escape(copy.english_status)}</span></p>
<h1 style="margin:8px 0 3px;font-size:22px;line-height:29px;word-break:break-word">{escape(title)}</h1>
<p style="margin:0;font-size:13px;color:#616a78">{escape(number)}</p>
<p style="margin:15px 0 3px;line-height:22px;font-size:15px">{escape(chinese)}</p>
<p lang="en" style="margin:0 0 15px;line-height:20px;font-size:13px;color:#525967">{escape(english)}</p>
{fact_strip(facts, copy.color, copy.tint, progress)}{cards_html}{_button(action) if action else ''}{note_html}{preview_html}
<table width="100%" cellpadding="0" cellspacing="0" style="border-top:1px solid #e6e9ef;margin-top:16px;border-collapse:collapse">{rows}</table>
</td></tr><tr><td bgcolor="#fafbfc" style="padding:12px 22px;border-top:1px solid #e6e9ef">{footer}</td></tr>
</table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>'''


def render_payload(payload, plan_url=None):
    """Render the facts frozen at transition time, including older summary-only payloads."""
    event = payload['kind']
    if event not in EVENT_COPY:
        raise ValueError(f'Unknown plan mail event: {event!r}')
    total = _count(payload['row_count'])
    if total is None:
        raise ValueError('Plan mail requires a nonnegative line count')
    copy = EVENT_COPY[event]
    title, number, actor = map(_one_line, (payload['plan_title'], payload['plan_number'], payload['actor_name']))
    market = _one_line(payload['market']).upper()
    if market == 'GB':
        market = 'UK'
    country = f'{COUNTRIES[market]} ({market})' if market in COUNTRIES else market
    warehouse, code = map(_one_line, (payload['warehouse_name'], payload['warehouse_code']))
    if warehouse == '—':
        warehouse = code
    elif code != '—' and code != warehouse:
        warehouse = f'{warehouse} ({code})'
    period = _one_line(payload['period'])
    details = [('仓库 / Warehouse', warehouse), ('国家 / Country', country), ('计划周期 / Period', period)]
    if payload.get('owner_name'):
        details.append(('计划员 / Planner', _one_line(payload['owner_name'])))
    version = _version_label(payload.get('version_no'))
    reviewed_version = _version_label(payload.get('reviewed_version_no'))
    if version and reviewed_version and reviewed_version != version:
        details.extend([('复审版本 / Reviewed version', reviewed_version), ('退回草稿 / Returned draft', version)])
    elif version:
        details.append(('当前版本 / Version', version))
    details.append(('本轮物料行数 / Lines this round', total))

    link = _plan_link(plan_url)
    fallback = f'登录 EASPhub，按计划编号 {number} 查找。 / Sign in to EASPhub and search for {number}.'
    chinese, english = copy.chinese.format(actor=actor), copy.english.format(actor=actor)
    summary = f'{copy.status} / {copy.english_status}'
    action = Action(copy.action, link) if link else None
    cards = []
    approved = _count(payload.get('approved_count'), total)
    flagged = _count(payload.get('flagged_count'), total)
    excluded = _count(payload.get('rejected_count'), total)
    reviewed = _count(payload.get('reviewed_count'), total)
    pending = _count(payload.get('pending_count'), total)
    supervisor = payload.get('recipient_policy') == 'reviewer'
    planner_result = payload.get('recipient_policy') == 'submitter' and event in ('RETURNED', 'RELEASE_RETURN')
    historical = bool(payload.get('already_resubmitted')) and event in ('RETURNED', 'RELEASE_RETURN')
    attention = _count(payload.get('attention_count'), total)
    facts = summary_facts(event, total, reviewed, pending, attention, approved, flagged, excluded)
    progress = progress_label(reviewed, pending, total) if event in (
        'IDLE_48H', 'TRANSFERRED', 'REVIEW_NUDGE', 'RESUBMITTED'
    ) else ''
    if event in ('APPROVED', 'RELEASE_RETURN'):
        quantities = release_totals(payload.get('release_quantities'), approved)
        facts.extend(quantities)
        if payload.get('release_quantities') and not quantities:
            details.append(('核准数量 / Quantities', '请核对本轮备料清单 / Check the release list'))
    if event in ('REVIEW_NUDGE', 'UNCLAIMED_24H', 'IDLE_48H'):
        since = _event_time(payload.get('waiting_since'))
        if since:
            details.append(('等待起点 / Waiting since', since))
    previews = _previews(payload, flagged) if planner_result else []
    preview_label = f'退回行摘要（{len(previews)}/{flagged}） / Returned line preview' if previews else ''
    # Historical 'reason' could contain private internal text. Only the explicitly shared field is eligible.
    note = _excerpt(payload.get('round_note'), 240) if planner_result else ''
    if event == 'RELEASE_RETURN':
        known_split = approved is not None and flagged is not None and approved > 0 and flagged > 0 and approved + flagged == total
        if known_split:
            summary = f'已放行 {approved} 行 · 退回 {flagged} 行 / {approved} released · {flagged} to revise'
        release_link = _section_link(link, 'released', payload.get('reviewed_version_id'))
        return_link = _section_link(link, 'returned', payload.get('version_id')) if reviewed_version else None
        # Older messages only have a link to the plan itself.
        split_links = bool(release_link and return_link)
        release_heading = f'已放行 {approved} 行 / {approved} released' if known_split else '已放行 / Released'
        return_heading = f'待修改 {flagged} 行 / {flagged} to revise' if known_split else '待修改 / To revise'
        return_label = '查看退回行 / View returned lines' if supervisor else '修改退回行 / Revise returned lines'
        release_instruction = ('计划员可按本轮备料清单下单。 / The planner can order from this round’s release list.'
                               if supervisor else '可按本轮备料清单的核准数量下单。 / Order the approved quantities on this round’s release list.')
        revise_instruction = ('计划员修改后重新提交。 / The planner revises and resubmits these lines.'
                              if supervisor else '这些行暂缓下单，修改后重新提交。 / Hold these lines, revise and resubmit.')
        if historical:
            return_heading = f'已重新提交 {version} / Resubmitted'
            revise_instruction = '这次退回已处理，无需根据旧邮件再次修改。 / This revision was submitted. No further edits are needed for this notice.'
            return_label = '查看最新进度 / View current status'
            return_link = link
            summary = (f'放行 {approved} 行 · 退回已处理 / {approved} released · Revision submitted'
                       if known_split else '放行并退回 · 已重提 / Revision submitted')
        cards = [
            ReleaseCard(release_heading, release_instruction,
                        Action('查看本轮备料清单 / View release list', release_link) if split_links else None, '#216444', '#edf6ef'),
            ReleaseCard(return_heading, revise_instruction,
                        Action(return_label, return_link) if split_links else None, '#815018', '#fff4df'),
        ]
        if split_links:
            action = None
    elif event == 'RETURNED':
        if flagged is not None:
            details.append(('标记需修改 / Flagged for revision', flagged))
        if historical:
            summary = '退回已处理 · 已重新提交 / Revision submitted'
            copy = copy._replace(status='退回已处理', english_status='Revision submitted')
            chinese = f'{actor} 曾退回本轮计划。{version} 已重新提交，无需根据旧邮件再次修改。'
            english = f'{version} has already been resubmitted. No further edits are needed for this notice.'
            action = Action('查看最新进度 / View current status', link) if link else None
        elif reviewed_version and link:
            action = Action(copy.action, _section_link(link, 'returned', payload.get('version_id')) or link)
    elif event == 'APPROVED':
        if approved is not None:
            details.append(('核准行数 / Approved lines', approved))
        if reviewed_version and link:
            action = Action(copy.action, _section_link(link, 'released', payload.get('version_id')) or link)
    elif event == 'REJECTED' and excluded is not None:
        details.append(('不执行行数 / Lines excluded', excluded))
    if event in ('RESUBMITTED', 'UNCLAIMED_24H', 'REVIEW_NUDGE', 'IDLE_48H'):
        changes = revision_summary(payload.get('changes'), total)
        if changes:
            zh, en = changes.split(' / ', 1)
            chinese += f' 本版{zh}。'
            english += f' This version has {en}.'
    if event == 'REVIEW_NUDGE' and (payload.get('state') == 'SUBMITTED'
                                     or payload.get('recipient_policy') == 'review_pool'):
        summary = '计划员催单 · 待领取 / Please claim'
        chinese = f'{actor} 提醒你领取这份补货计划。请先确认当前负责人。'
        english = f'{actor} asks you to claim this plan. Please check the current assignment first.'
        action = Action('打开计划领取 / Open for review', link) if link else None
    elif event in ('REVIEW_NUDGE', 'IDLE_48H', 'TRANSFERRED') and progress:
        if pending:
            summary = f'{copy.status} · 待审 {pending} 行 / {copy.english_status} · {pending} pending'
            if event == 'TRANSFERRED':
                chinese += f' 请继续处理余下 {pending} 行。'
                english += f' Review the remaining {line_count(pending)}.'
        else:
            summary = f'待终审 · {copy.status} / Final decision needed'
            copy = copy._replace(status='待终审', english_status='Final decision needed')
            prefix = {'TRANSFERRED': f'{actor} 已将本轮转交给你。', 'IDLE_48H': '本轮已停留 48 小时。',
                      'REVIEW_NUDGE': f'{actor} 提醒你完成本轮处理。'}[event]
            chinese = prefix + '全部行已审，请确认终审结果。'
            context = {'TRANSFERRED': f'{actor} transferred this review to you.',
                       'IDLE_48H': 'There has been no review activity for 48 hours.',
                       'REVIEW_NUDGE': f'{actor} asks you to complete this review.'}[event]
            english = context + ' All lines have a decision. Confirm the final outcome in the plan.'
            action = Action('核对终审结果 / Check final decision', link) if link else None
            declined = _count(payload.get('declined_count'), total)
            if declined:
                chinese += f' 其中 {declined} 行不批准，请核对退回范围。'
                english += f" Check the {line_count(declined, 'declined ')} before closing this round."
    cumulative = _count(payload.get('released_total'))
    if event in ('APPROVED', 'REJECTED', 'RELEASE_RETURN', 'RETURNED', 'RESUBMITTED') and cumulative:
        details.append(('历次累计已放行 / Released across rounds', cumulative))
        if event in ('RETURNED', 'REJECTED', 'RESUBMITTED'):
            chinese += f' 此前已放行的 {cumulative} 行仍可按原清单备料。'
            english += f" The {line_count(cumulative, 'previously released ')} can still be ordered."
        if event == 'REJECTED':
            summary = f'本轮 {total} 行不执行 / {line_count(total)} declined this round'
            copy = copy._replace(status='本轮未通过', english_status='Round declined')
        if event == 'APPROVED' and approved is not None and cumulative > approved:
            summary = f'本轮放行 {approved} 行 / {approved} newly released'
            chinese = f'{actor} 已核准本轮 {approved} 行。本次下单请使用本版备料清单，此前放行的 {cumulative - approved} 行已在前次清单中。'
            english = (f'{actor} approved {line_count(approved)} this round. Use this version’s release list for ordering. '
                       f'Earlier lists already cover the other {line_count(cumulative - approved)}.')
    if event in ('SUBMITTED', 'RESUBMITTED'):
        summary = f'{copy.status} · {total} 行 / {copy.english_status} · {line_count(total)}'
        if attention is not None and event == 'RESUBMITTED':
            details.append(('提交时有提醒 / Flagged at submission', attention))
    if event == 'CLAIMED':
        summary = '复审已领取 · 无需操作 / No action needed'
    if event in ('APPROVED', 'REJECTED') and supervisor:
        chinese += ' 此邮件供主管跟进。'
        english += ' This is the supervisor’s copy.'
    occurred = _event_time(payload.get('occurred_at'))
    if occurred:
        details.append(('操作时间 / Event time', occurred))

    # Keep the action, market and version visible in a narrow inbox. Include the
    # stable plan number for search even when the plan title is long.
    zh, _, en = summary.partition(' / ')
    rounds = (f'{reviewed_version} → {version}' if reviewed_version and version and reviewed_version != version
              else version or reviewed_version)
    location = ' '.join(x for x in (market, rounds) if x)
    subject = ' | '.join((f"{zh} / {en.split(' · ')[0]}", location, _excerpt(title, 32), number[:64]))
    preheader = ' · '.join([_one_line(payload.get('warehouse_name') or code),
                            *[f"{k.split(' / ')[0]} {v}" for k, v in facts], chinese])

    plain = [f'EASPhub · {copy.status} / {copy.english_status}', f'{title} | {number}', '', chinese, english]
    if facts:
        plain.extend(('', '  |  '.join(f'{name} {value}' for name, value in facts)))
    for card in cards:
        plain.extend(('', card.title, card.explanation))
        if card.action:
            plain.extend((card.action.label, card.action.url))
    if action:
        plain.extend(('', action.label, action.url))
    if note:
        plain.extend(('', '整单备注 / Review note', note))
    if previews:
        plain.extend(('', preview_label))
        for code, name, reason in previews:
            plain.extend((f'{code} {name}'.rstrip(), reason))
    plain.append('')
    plain.extend(f'{label}: {value}' for label, value in details)
    plain.extend(('', f'在平台查看计划 / View plan in EASPhub: {link}' if link else fallback))
    return {'sender_name': SENDER_NAME, 'subject': subject, 'text': '\n'.join(plain),
            'html': _html(copy, title, number, summary, chinese, english, cards, previews, preview_label,
                          note, details, action, link, fallback, facts, progress, preheader)}


def render_workflow_mail(event, *, plan_number, plan_title, market, warehouse_name,
                         warehouse_code, period, line_count, actor_name, plan_url=None,
                         version_no=None, flagged_count=None, approved_count=None, rejected_count=None):
    """Render using the original summary-only API."""
    return render_payload({'kind': event, 'plan_number': plan_number, 'plan_title': plan_title,
                           'market': market, 'warehouse_name': warehouse_name, 'warehouse_code': warehouse_code,
                           'period': period, 'row_count': line_count, 'actor_name': actor_name,
                           'version_no': version_no, 'flagged_count': flagged_count, 'approved_count': approved_count,
                           'rejected_count': rejected_count}, plan_url)
