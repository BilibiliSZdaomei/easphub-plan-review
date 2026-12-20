"""Localise the bundled blank templates without rewriting formulas, styling or uploaded files."""
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
from xml.dom import minidom
from zipfile import ZipFile

COPY = json.loads((Path(__file__).parent / "templates" / "workbook-en.json").read_text("utf-8"))
HEADERS = COPY["headers"]
HEADERS.update({'销量趋势':'Sales trend', '是否可以空运':'Air freight allowed', '海运调整后数量':'Revised sea quantity', '空运调整后数量':'Revised air quantity', '下单总数量':'Total order quantity',
                '首次审批是否同意':'Initial review decision','计划备注':'Planner notes','复审备注':'Review note','未清（在途+在订-缺货）':'Net outstanding quantity',
                '目标库存---稳态更换率':'Replacement-based stock target','目标库存---销量':'Sales-based stock target'})
REASONS = {en: zh for zh, en in COPY["reasons"].items()}


def canonical_workbook_header(value):
    if not isinstance(value, str) or "\n" not in value:
        return value
    lines = value.splitlines()
    if len(lines) != 2:
        return value
    english, chinese = lines
    if (HEADERS.get(chinese) == english or (
            re.fullmatch(r"\d{4}-\d{2} 销量", chinese) and english == chinese[:7] + " sales")):
        return chinese
    return value


def elements(node, name):
    return node.getElementsByTagNameNS("*", name)


def set_text(element, value):
    if element.firstChild:
        element.firstChild.nodeValue = value
    else:
        element.appendChild(element.ownerDocument.createTextNode(value))


def edit_xml(content, action):
    with minidom.parseString(content) as document:
        action(document)
        return document.toxml(encoding="UTF-8")


def english_headers(content, months, month_cols="NOPQRS"):
    # The remaining rows can be many MB of formulas. Keep their XML byte-for-byte.
    end = content.index(b"</row>") + len(b"</row>")
    closing = b"</sheetData></worksheet>"

    def change(document):
        row = elements(document, "row")[0]
        row.setAttribute("ht", "54")
        for col in elements(document, "col"):
            col.setAttribute("width", str(max(21, float(col.getAttribute("width")))))
        for cell in elements(row, "c"):
            node = elements(cell, "t")[0]
            chinese = node.firstChild.nodeValue.splitlines()[0]
            col = cell.getAttribute("r")[:-1]
            if months and col in tuple(month_cols):
                month = months[month_cols.index(col)]
                en, chinese = month + " sales", month + " 销量"
            else:
                en = HEADERS[chinese]
            set_text(node, en + "\n" + chinese)
    header = edit_xml(content[:end] + closing, change).removesuffix(closing)
    rest = content[end:]
    if not months:
        # Keep the order and limits of the existing data-validation list.
        reasons = COPY["reasons"]
        rest = rest.replace(('"' + ','.join(reasons) + '"').encode(),
                            ('"' + ','.join(reasons.values()) + '"').encode())
    return header + rest


def english_notes(content, notes, review_logic=False):
    def change(doc):
        for comment in elements(doc, "comment"):
            ref = comment.getAttribute("ref")
            col = re.match(r"[A-Z]+", ref).group()
            index = 0
            for char in col:
                index = index * 26 + ord(char) - 64
            text = ("Used by offline Excel formulas. Reviewers and administrators manage the published rules in the system."
                    if review_logic else notes[index - 1])
            set_text(elements(comment, "t")[0], text)
    return edit_xml(content, change)


def english_guide(content, labels):
    def change(doc):
        for cell in elements(doc, "c"):
            ref = cell.getAttribute("r")
            if ref in labels:
                set_text(elements(cell, "t")[0], labels[ref])
    return edit_xml(content, change)


@lru_cache(maxsize=8)
def english_workbook(asset, revision, months=()):
    is_v3 = bool(months)
    notes = COPY["v3_notes" if is_v3 else "quantity_notes"]
    guide = COPY["v3_guide" if is_v3 else "quantity_guide"]
    indicators = asset.name == 'plan-review-v4-1217.xlsx'
    if indicators or asset.name in ('plan-review-v3-1130.xlsx','plan-review-v4-1211.xlsx'):
        notes = list(notes)
        notes[22:29] = [
            'Enter net outstanding as in-transit plus on-order minus shortage. Exclude on-hand stock. Negative values are allowed.',
            *notes[25:28], 'Enter the sea freight plan. Fill at least one of AA and AB; enter 0 for no order.',
            'Enter air freight, or leave blank for sea-only replenishment.',
            'Calculated. On-hand (V) plus net outstanding (W), sea (AA) and air (AB).',
        ]
        notes[31] = 'Calculated. Uses net outstanding for both the small-part quantity and the ordinary-part cover threshold.'
        notes[37] = 'Calculated. Small and accessory parts take priority, then missing installed base and vehicle parc, then stock bounds.'
        guide = {**guide,'A1':'V3-1130 plan review guide','A9':'X · Replacement rate','A10':'Y / Z · Stock targets',
                 'B7':'Enter sea in AA and air in AB. Fill at least one; 0 means no order. Net outstanding in W excludes on-hand stock.'}
    if indicators or asset.name == 'plan-review-v4-1211.xlsx':
        notes[10] = 'Calculated from FOB USD and unit volume for this material.'
        notes[26:28] = ['Original sea quantity. Use AO after return.', 'Original air quantity. Use AP after return.']
        notes[39:43] = ['Recorded review decision.', 'Blank keeps the current sea quantity. Zero cancels sea.',
                        'Blank keeps the current air quantity. Zero cancels air.',
                        'Calculated advice for the revised quantities. The review decision is recorded separately.', 'Optional planner notes.']
        guide = {**guide, 'A1':'V4-1211 plan review guide', 'A17':'Adjusted advice',
                 'A18':'Offline unit values',
                 'B18':'Use column M on 价格 for unit FOB in USD and column AM on 体积 for unit volume in cm³. Enter part numbers as text in A. The last matching price and first matching volume apply.',
                 'A19':'Update this plan',
                 'B19':'Save and reimport the entire workbook to update only this plan. A blank value means missing. Unit volume must be positive.',
                 'B5':'Leave K:M, AC:AM and AQ untouched. AQ shows advice for the revised quantities. The system recalculates the plan on import.',
                 'B6':'AN records the decision. AO and AP are for revisions after return. AR is for notes. These fields can be blank on first import.',
                 'B15':'AN records the decision. After return, keep AA and AB unchanged and edit AO and AP.',
                 'B17':'AO revises sea, AP revises air. Blank keeps the last amount. Zero cancels that mode. AQ shows advice and AR is for notes.'}
    if indicators:
        notes[11] = notes[11].replace('Q:S', 'R:T')
        notes[12] = notes[12].replace('N:S', 'O:T')
        notes.insert(13, 'Calculated. Compares the 3-month and 6-month averages. See Review Logic H27.')
        notes.insert(29, 'Calculated from the excluded transport modes in the volume sheet. Check missing data before using air.')
        notes[27:29] = ['Original sea quantity. Use AQ after return.', 'Original air quantity. Use AR after return.']
        notes[30] = 'On-hand plus net outstanding and the declared sea and air quantities.'
        guide = {**guide, 'A1':'V4-1217 plan review guide',
                 'B4':'O to T are the six prior months. Enter current sales in U and shortage in V, including zero.',
                 'B5':'Leave K:N, AD:AO and AS untouched. N shows the sales trend, AD checks air restrictions and AS shows revised advice. Verify missing air data.',
                 'B6':'AP records the decision. AQ and AR are for revisions after return. AT is for notes. These fields can be blank on first import.',
                 'B7':'Enter sea in AB and air in AC. Net outstanding in X excludes on-hand stock.',
                 'A9':'Y · Replacement rate','A10':'Z / AA · Stock targets',
                 'B15':'After return, export the latest draft. Keep AB and AC unchanged and edit AQ and AR.',
                 'B17':'AQ revises sea, AR revises air. Blank keeps the last amount. Zero cancels that mode. AS shows advice and AT is for notes.'}
    output = BytesIO()
    with ZipFile(asset) as source, ZipFile(output, "w") as result:
        for entry in source.infolist():
            data = source.read(entry)
            if entry.filename == "xl/worksheets/sheet1.xml":
                data = english_headers(data, months, "OPQRST" if indicators else "NOPQRS")
            elif entry.filename == "xl/worksheets/sheet2.xml":
                data = english_guide(data, guide)
            elif entry.filename.startswith("xl/comments/comment") and entry.filename.endswith(".xml"):
                data = english_notes(data, notes, is_v3 and entry.filename.endswith("2.xml"))
            result.writestr(entry, data)
    return output.getvalue()
