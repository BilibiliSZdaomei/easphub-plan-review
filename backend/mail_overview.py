"""Small, bilingual summaries for the email preview, plain text and HTML alternatives."""

from html import escape
import re


def progress_label(reviewed, pending, total):
    if not total or reviewed is None or pending is None or reviewed + pending != total:
        return ''
    # Do not round a large, unfinished plan up to 100%.
    tenths = min(999, round(1000 * reviewed / total)) if pending else 1000
    return f'{tenths / 10:g}%'


def summary_facts(kind, total, reviewed, pending, attention, approved, flagged, excluded):
    progress = progress_label(reviewed, pending, total)
    if kind in ('IDLE_48H', 'TRANSFERRED', 'REVIEW_NUDGE', 'RESUBMITTED') and progress:
        return [
            ('复审进度 / Progress', progress),
            ('已审 / Reviewed', f'{reviewed:,}'),
            ('待审 / Pending', f'{pending:,}'),
        ]
    if kind in ('SUBMITTED', 'UNCLAIMED_24H'):
        facts = [('本轮物料行 / Lines', f'{total:,}')]
        if attention is not None:
            facts.append(('提交提醒行 / Flagged', f'{attention:,}'))
        return facts
    if kind == 'RETURNED':
        facts = [('本轮放行 / Released', '0')]
        if flagged is not None:
            facts.append(('标记修改 / Flagged', f'{flagged:,}'))
        return facts
    if kind == 'APPROVED' and approved is not None:
        return [('本轮放行 / Released', f'{approved:,}')]
    if kind == 'REJECTED' and excluded is not None:
        return [('不执行 / Excluded', f'{excluded:,}')]
    return []


def release_totals(snapshot, approved):
    """Show only complete release totals, without mixing pieces and other units."""
    if not isinstance(snapshot, dict) or not approved or snapshot.get('rows') != approved:
        return []
    sea, air = snapshot.get('sea'), snapshot.get('air')
    if not isinstance(sea, dict) or not isinstance(air, dict) or not sea or sea.keys() != air.keys():
        return []
    if snapshot.get('invalid') or len(sea) > 2:
        return []
    for unit in sea:
        if not isinstance(unit, str) or not unit.isprintable() or not 1 <= len(unit) <= 8:
            return []
        for amount in (sea[unit], air[unit]):
            if not isinstance(amount, str) or not re.fullmatch(r'[0-9]{1,14}(?:\.[0-9]{1,8})?', amount):
                return []
    def display(amounts):
        return ' · '.join(f'{amounts[u]} {u}' for u in sorted(amounts))
    return [('本轮海运 / Sea', display(sea)), ('本轮空运 / Air', display(air))]


def line_count(count, prefix=''):
    label = 'line' if count == 1 else 'lines'
    return f'{count} {prefix}{label}'


def revision_summary(changes, total):
    if not isinstance(changes, dict):
        return ''
    fields = [('quantity', '数量调整', 'with revised quantities'), ('added', '新增', 'added'),
              ('basis', '资料变更', 'with updated data'), ('note', '仅改说明', 'with changes to notes only')]
    values = [changes.get(key, 0) for key, _, _ in fields]
    if any(type(n) is not int or n < 0 for n in values) or sum(values) > total:
        return ''
    if not sum(values):
        return ''
    zh = '、'.join(f'{cn} {n} 行' for (_, cn, _), n in zip(fields, values) if n)
    en = ', '.join(f'{line_count(n)} {name}' for (_, _, name), n in zip(fields, values) if n)
    return f'{zh} / {en}'


def fact_strip(facts, color, tint, progress):
    if not facts:
        return ''
    columns = []
    for label, value in facts:
        columns.append(f'''<td width="{100 // len(facts)}%" valign="top" style="padding:10px 9px;overflow-wrap:anywhere">
<div style="color:#485467;font-size:12px;line-height:17px">{escape(label)}</div>
<div style="font-size:18px;font-weight:bold;line-height:25px;color:{color}">{escape(value)}</div></td>''')
    bar = ''
    if progress:
        fill = '' if progress == '0%' else f'<td height="4" width="{progress}" bgcolor="{color}" style="font-size:1px;line-height:4px">&nbsp;</td>'
        rest = '' if progress == '100%' else '<td height="4" bgcolor="#dfe6ef" style="font-size:1px;line-height:4px">&nbsp;</td>'
        bar = f'<tr><td colspan="{len(facts)}"><table width="100%" role="presentation" cellpadding="0" cellspacing="0"><tr>{fill}{rest}</tr></table></td></tr>'
    return f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{tint}"
style="border-radius:8px;table-layout:fixed;margin:0 0 15px"><tr>{''.join(columns)}</tr>{bar}</table>'''
