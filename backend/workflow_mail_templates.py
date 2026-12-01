"""Bilingual transactional email rendered from a workflow event snapshot."""
from html import escape
from typing import NamedTuple
from urllib.parse import urlsplit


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
        '{actor} 提交了补货计划。请领取计划，核对物料和补货数量。',
        '{actor} submitted this plan. Claim it to review the parts and replenishment quantities.',
        '领取复审 / Open for review',
    ),
    'RESUBMITTED': EventCopy(
        '已重新提交', 'Revised plan ready',
        '{actor} 已提交修改后的计划。请领取新版本，核对上次退回的物料。',
        '{actor} resubmitted the plan. Claim the new version and check the lines returned for changes.',
        '复审新版本 / Review revision',
    ),
    'CLAIMED': EventCopy(
        '复审已领取', 'Review claimed',
        '{actor} 已领取这份计划，正在负责复审。',
        '{actor} has claimed this plan and will handle the review.',
        '查看计划 / View plan', '#465368', '#edf0f5',
    ),
    'TRANSFERRED': EventCopy(
        '复审已转交给你', 'Review handed over',
        '{actor} 已将复审转交给你。已有决定已保留，请接着处理剩余物料。',
        '{actor} transferred the review to you. Previous decisions are saved. Continue with the remaining lines.',
        '继续复审 / Continue review',
    ),
    'RETURNED': EventCopy(
        '整单退回修改', 'Changes requested',
        '{actor} 已退回整份计划。请查看复审决定，在新版本中修改后重新提交。',
        '{actor} returned the plan. Check the review decisions, make changes in the new version and resubmit.',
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
        '{actor} 已完成复审，本版本全部物料均不执行。可在计划中查看逐行决定。',
        '{actor} completed the review. No lines in this version will proceed. Open the plan for the individual decisions.',
        '查看复审结果 / View outcome', '#93393b', '#fae9ea',
    ),
}
COUNTRIES = {
    'NL': 'Netherlands', 'UK': 'United Kingdom', 'DE': 'Germany', 'IT': 'Italy',
    'FR': 'France', 'ES': 'Spain', 'PL': 'Poland', 'CH': 'Switzerland',
    'SE': 'Sweden', 'UZ': 'Uzbekistan',
}


def _one_line(value):
    text = ''.join(char if char.isprintable() else ' ' for char in str(value or ''))
    return ' '.join(text.split()) or '—'


def _plan_link(url):
    if not isinstance(url, str) or not url or any(c.isspace() or not c.isprintable() or c == '\\' for c in url):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ('http', 'https') and parsed.hostname and parsed.username is None and parsed.password is None:
            return url
    except ValueError:
        pass
    return None


def _html(copy, title, number, details, chinese, english, link, fallback):
    rows = ''.join(
        f'<tr><th scope="row" align="left" style="padding:9px 10px 9px 0;border-bottom:1px solid #e6e9ef;'
        f'font-size:13px;font-weight:normal;color:#525967;vertical-align:top">{escape(label)}</th>'
        f'<td align="right" style="padding:9px 0;border-bottom:1px solid #e6e9ef;font-size:14px;'
        f'font-weight:bold;word-break:break-word">{escape(str(value))}</td></tr>'
        for label, value in details
    )
    if link:
        href = escape(link, quote=True)
        action = f'''<table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td bgcolor="#366bb9" style="border-radius:7px;mso-padding-alt:12px 20px">
<a href="{href}" style="background:#366bb9;color:#ffffff;font-weight:bold;text-decoration:none;display:inline-block;padding:12px 20px;border-radius:7px;font-size:14px">{escape(copy.action)}</a>
</td></tr></table>
<p style="font-size:12px;line-height:19px;color:#606876;margin:16px 0 0">计划链接 / Plan link<br>
<a style="color:#366bb9;word-break:break-all" href="{href}">{href}</a></p>'''
    else:
        action = f'<p style="margin:0;font-size:13px;color:#525967">{escape(fallback)}</p>'
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(copy.status)} · {escape(title)}</title></head>
<body style="margin:0;padding:0;background:#f4f5f8;color:#20242c;font-family:Arial,'Microsoft YaHei',sans-serif">
<table role="presentation" cellpadding="0" cellspacing="0" width="100%" bgcolor="#f4f5f8"><tr><td align="center" style="padding:22px 12px">
<!--[if mso]><table role="presentation" width="580" cellpadding="0" cellspacing="0"><tr><td><![endif]-->
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#ffffff" style="max-width:580px;background:#ffffff;border:1px solid #dde1e8;border-radius:12px">
<tr><td style="padding:18px 24px;border-bottom:1px solid #e6e9ef">
<table role="presentation" cellpadding="0" cellspacing="0" width="100%"><tr>
<td style="font-size:23px;color:#24272d;letter-spacing:-1px"><strong>EASP</strong>hub</td>
<td align="right" style="font-size:12px;color:#525967">计划审核 / Plan review</td></tr></table></td></tr>
<tr><td style="padding:24px">
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td bgcolor="{copy.tint}" style="padding:5px 9px;border-radius:5px;font-size:12px;font-weight:bold;color:{copy.color}">{copy.status} &nbsp;·&nbsp; <span lang="en">{copy.english_status}</span></td></tr></table>
<h1 style="margin:14px 0 3px;font-size:24px;line-height:32px;font-weight:bold;word-break:break-word">{escape(title)}</h1>
<p style="margin:0;color:#616a78;font-size:13px">{escape(number)}</p>
<p style="margin:19px 0 4px;font-size:15px;line-height:23px">{escape(chinese)}</p>
<p lang="en" style="margin:0 0 14px;font-size:13px;line-height:20px;color:#525967">{escape(english)}</p>
<table cellpadding="0" cellspacing="0" width="100%" style="border-top:1px solid #e6e9ef;border-collapse:collapse">{rows}</table></td></tr>
<tr><td style="padding:0 24px 24px">{action}</td></tr>
</table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>'''


def render_workflow_mail(event, *, plan_number, plan_title, market, warehouse_name,
                         warehouse_code, period, line_count, actor_name, plan_url=None,
                         version_no=None, flagged_count=None, approved_count=None, rejected_count=None):
    if event not in EVENT_COPY:
        raise ValueError(f'Unknown plan mail event: {event!r}')
    if type(line_count) is not int or line_count < 0:
        raise ValueError('Plan mail requires a nonnegative line count')
    copy = EVENT_COPY[event]
    title, number, actor = map(_one_line, (plan_title, plan_number, actor_name))
    market = _one_line(market).upper()
    if market == 'GB':
        market = 'UK'
    country = f'{COUNTRIES[market]} ({market})' if market in COUNTRIES else market
    warehouse, code = map(_one_line, (warehouse_name, warehouse_code))
    if warehouse == '—':
        warehouse = code
    elif code != '—' and code != warehouse:
        warehouse = f'{warehouse} ({code})'
    period = _one_line(period)
    details = [('仓库 / Warehouse', warehouse), ('国家 / Country', country), ('计划周期 / Period', period)]
    if type(version_no) is int and version_no > 0:
        details.append(('当前版本 / Version', f'V{version_no}'))
    details.append(('物料行数 / Lines', line_count))
    decision_counts = {
        'RETURNED': ('标记需修改 / Flagged for revision', flagged_count),
        'APPROVED': ('核准行数 / Approved lines', approved_count),
        'REJECTED': ('不执行行数 / Lines excluded', rejected_count),
    }
    if event in decision_counts:
        label, count = decision_counts[event]
        if type(count) is int and 0 <= count <= line_count:
            details.append((label, count))
    link = _plan_link(plan_url)
    fallback = f'登录 EASPhub，按计划编号 {number} 查找。 / Sign in to EASPhub and search for {number}.'
    chinese, english = copy.chinese.format(actor=actor), copy.english.format(actor=actor)
    status = f'{copy.status} / {copy.english_status}'
    plain = [f'EASPhub · {status}', f'{title} | {number}', '', chinese, english, '']
    plain.extend(f'{label}: {value}' for label, value in details)
    plain.extend(('', f'{copy.action}\n{link}' if link else fallback))
    return {
        'sender_name': SENDER_NAME,
        'subject': f'{status} · {title[:60]} · {number[:64]}',
        'text': '\n'.join(plain),
        'html': _html(copy, title, number, details, chinese, english, link, fallback),
    }


def render_payload(payload, plan_url=None):
    """Include summary fields only. Keep line items, review notes and addresses in the platform."""
    return render_workflow_mail(
        payload['kind'], plan_number=payload['plan_number'], plan_title=payload['plan_title'],
        market=payload['market'], warehouse_name=payload['warehouse_name'],
        warehouse_code=payload['warehouse_code'], period=payload['period'],
        line_count=payload['row_count'], actor_name=payload['actor_name'], plan_url=plan_url,
        version_no=payload.get('version_no'), flagged_count=payload.get('flagged_count'),
        approved_count=payload.get('approved_count'), rejected_count=payload.get('rejected_count'),
    )
