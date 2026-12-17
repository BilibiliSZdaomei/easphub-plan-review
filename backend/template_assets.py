from pathlib import Path
from functools import lru_cache
from io import BytesIO
import json
import re
from xml.dom import minidom
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .periods import previous_sales_months
from .workbook_language import english_workbook


_DIRECTORY = Path(__file__).parent / "templates"
V4_1217_ASSET = _DIRECTORY / "plan-review-v4-1217.xlsx"
WORKBOOK_TEMPLATES = {
    "v4": (_DIRECTORY / "plan-review-v4-1211.xlsx", "计划审核V4-1211模板.xlsx"),
    "v3": (_DIRECTORY / "plan-review-v3.xlsx", "计划审核V3模板.xlsx"),
    "v3_1130": (_DIRECTORY / "plan-review-v3-1130.xlsx", "计划审核V3-1130模板.xlsx"),
    "plan": (_DIRECTORY / "replenishment-plan.xlsx", "补货计划模板.xlsx"),
    "v2": (_DIRECTORY / "plan-review-v2.xlsx", "计划审核V2模板.xlsx"),
}


TEMPLATE_ROWS = (100, 500, 1000, 2000)


@lru_cache(maxsize=6)
def sized_template(content, rows, *, quantity_only=False):
    """Resize the bundled input grid and its companion formulas before adding master data."""
    if rows not in TEMPLATE_ROWS:
        raise ValueError("模板行数仅支持 100、500、1000 或 2000")
    original = 10000 if quantity_only else 2000
    if rows == original:
        return content

    last = str(rows + 1).encode()
    # The bundled sheets list each row in order. Keep the header and the first
    # N data rows byte-for-byte, including styles, notes and bilingual formulas.
    first_omitted = f'<row r="{rows + 2}"'.encode()
    grid_range = re.compile(rb'((?:sqref|ref)="[A-Z]+\d+:[A-Z]+)' + str(original + 1).encode() + rb'(?=")')
    output = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(output, "w") as target:
        for entry in source.infolist():
            data = source.read(entry)
            if entry.filename in ("xl/worksheets/sheet1.xml", "xl/worksheets/sheet4.xml"):
                cut = data.index(first_omitted)
                end = data.index(b"</sheetData>", cut)
                data = grid_range.sub(lambda m: m[1] + last, data[:cut] + data[end:])
            elif entry.filename == "xl/workbook.xml" and not quantity_only:
                # The hidden filter definition must end on the same row as the grid.
                data = data.replace(b"$2001</definedName>", b"$" + last + b"</definedName>")
            elif entry.filename == "xl/worksheets/sheet2.xml" and not quantity_only:
                data = data.replace(b"2,000", f"{rows:,}".encode())
            target.writestr(entry, data)
    return output.getvalue()


def dated_v3_template(period, lang="zh", package=None, source=None, *, rows=2000, layout=None):
    """Render a download. Never substitute a partial workbook for the 1217 template."""
    from .v4 import is_v4, has_indicators
    indicators = has_indicators(package or {})
    if indicators and not (layout and getattr(source, "archive", None)):
        from .template_1217 import MISSING
        raise ValueError(MISSING)
    content = template_grid(period, lang, package, rows=rows)
    if not is_v4(package or {}) or source is None:
        return content
    if indicators:
        from .template_1217 import assemble
        content = assemble(content, layout, tuple(package.get("overrides", {}).items()))
    if getattr(source, "archive", None):
        from .reference_archive import embed, template_with_sheets
        if source.overrides:
            return embed(content, source.archive, source.overrides)
        return template_with_sheets(content, source.archive)
    return populate_reference(content, source.payload, (5, 6))


def template_grid(period, lang="zh", package=None, *, rows=2000):
    """Internal calculation grid, before private material sheets are attached."""
    from .v4 import is_v4, minimum_stock, has_indicators
    current_v4 = is_v4(package or {})
    new_layout = package is not None and package.get('v3_revision') == '2026-11-30'
    asset,_=WORKBOOK_TEMPLATES["v4" if current_v4 else "v3_1130" if new_layout else "v3"]
    indicators = has_indicators(package or {})
    if indicators:
        asset = V4_1217_ASSET
    months = previous_sales_months(period)
    if new_layout:
        # Only the categories, thresholds and approved type exceptions used by Excel leave the server.
        config = {k: package[k] for k in ('params','keywords','overrides') if k in package}
        if current_v4:
            config['minimum_stock'] = minimum_stock(package)
        content = _configured_1130(asset, asset.stat().st_mtime_ns, months, lang, json.dumps(config, sort_keys=True))
        return sized_template(content, rows)
    render = english_workbook if lang == "en" else _month_headers
    return sized_template(render(asset,asset.stat().st_mtime_ns,months), rows)


_PARAMETER_ROWS = (
    'fixed_ab','fixed_non_ab','fleet_low_threshold','target_ratio_threshold','upper_months_key','upper_months_non_key',
    'dangerous_fleet_threshold','dangerous_ratio','dangerous_fixed','maintenance_fixed','maintenance_fleet_low_ratio',
    'maintenance_fleet_high_ratio','maintenance_lower_months','maintenance_upper_months','small_display_upper',
    'delay_on_hand_months','delay_net_months','delay_vehicle_parc','small_delay_qty','turnover_low_months','turnover_high_months',
)


@lru_cache(maxsize=4)
def _configured_1130(asset, revision, months, lang, config_json):
    render = english_workbook if lang == 'en' else _month_headers
    content = render(asset, revision, months)
    config = json.loads(config_json)
    output = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(output, 'w') as result:
        for entry in source.infolist():
            data = source.read(entry)
            if entry.filename == 'xl/worksheets/sheet2.xml' and 'minimum_stock' in config:
                title = b'V4-1217' if asset == V4_1217_ASSET else (b'V4-1212' if config['minimum_stock']==0 else b'V4-1211')
                data = data.replace(b'V4-1130',title).replace(b'V4-1211',title)
            elif entry.filename == 'xl/worksheets/sheet3.xml' and 'keywords' in config:
                data = _configured_rules(data, config)
            elif entry.filename == 'xl/worksheets/sheet1.xml' and 'keywords' in config:
                if asset == V4_1217_ASSET:
                    from .v4 import trend_labels
                    for old, label in zip(trend_labels(0.5), trend_labels(config['params']['sales_trend_ratio'])):
                        data = data.replace(old.encode(), label.encode())
                elif config.get('minimum_stock') == 0:
                    # Only change AH in the generated copy. Do not edit the 1211 original.
                    data = re.sub(rb'(<c r="AH[0-9]+"[^>]*><f[^>]*>[^<]*?)MAX\(1,ROUND\(',
                                  rb'\g<1>MAX(0,ROUND(',data)
                # The bundled template reserves 100 entries. Size its formula ranges to the
                # published catalogs, including the last entry and an empty catalog.
                for column, group in (('I', 'maintenance'), ('J', 'manual')):
                    end = max(3, len(config['keywords'].get(group, ())) + 2)
                    span = f'${column}$3:${column}$'
                    data = data.replace((span+'102').encode('ascii'), (span+str(end)).encode('ascii'))
            result.writestr(entry, data)
    return output.getvalue()


def _configured_rules(data, config):
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    sheet = ET.fromstring(data)
    grid = sheet.find(ns+'sheetData')
    records = {int(row.get('r')):row for row in grid}
    groups = {'D':'small', 'E':'dangerous', 'F':'no_stock', 'I':'maintenance', 'J':'manual'}
    changes = {2: {'O':len(config.get('overrides',{}))}}
    for row in grid:
        if int(row.get('r')) < 3: continue
        for cell in list(row):
            if cell.get('r').rstrip('0123456789') in groups:
                row.remove(cell)
    for column, key in groups.items():
        words = (word.strip() for word in config['keywords'].get(key, []) if word.strip())
        for idx, word in enumerate(words, 3):
            changes.setdefault(idx, {})[column] = word
    for idx, key in enumerate((*_PARAMETER_ROWS,*(k for k in ('large_volume_cm3','high_price_usd','medium_price_usd') if k in config['params'])), 3):
        changes.setdefault(idx, {})['H'] = config['params'][key]
    if "sales_trend_ratio" in config["params"] and grid.find(f"{ns}row[@r='27']/{ns}c[@r='G27']") is not None:
        changes.setdefault(27, {})["H"] = config["params"]["sales_trend_ratio"]
    for idx, (code, group) in enumerate(config.get('overrides', {}).items(), 3):
        changes.setdefault(idx, {}).update(L=code,M=group)
    for idx, values in sorted(changes.items()):
        row = records.get(idx)
        if row is None:
            row = ET.SubElement(grid, ns+'row', {'r':str(idx)})
        for column, value in values.items():
            ref = column+str(idx)
            cell = row.find(f"{ns}c[@r='{ref}']")
            if cell is None:
                cell = ET.SubElement(row,ns+'c',r=ref)
            for child in list(cell): cell.remove(child)
            if isinstance(value, str) and column not in ('O','H'):
                cell.set('t','inlineStr')
                ET.SubElement(ET.SubElement(cell,ns+'is'),ns+'t').text = value
            else:
                cell.set('t','n')
                ET.SubElement(cell,ns+'v').text = str(value)
        row[:] = sorted(row, key=lambda cell:cell.get('r').rstrip('0123456789'))
    grid[:] = sorted(grid, key=lambda row:int(row.get('r')))
    sheet.find(ns+'dimension').set('ref', f'A1:O{max(int(row.get("r")) for row in grid)}')
    return ET.tostring(sheet, encoding='utf-8')


@lru_cache(maxsize=2)
def _lookup_xml(payload):
    from .v4_sources import unpack
    from xml.sax.saxutils import escape
    columns=[[],[]]
    for code,pair in unpack(payload).items():
        for idx,value in enumerate(pair[:2]):
            air = pair[2] if idx == 1 and len(pair) > 2 else None
            row=len(columns[idx])+2
            cells = f'<c r="A{row}" t="inlineStr"><is><t>{escape(code)}</t></is></c>'
            if value is not None:
                key = "AM" if idx else "M"
                cells += f'<c r="{key}{row}" t="n"><v>{value}</v></c>'
            if idx == 1:
                excluded = {"是": "", "否": "AIR"}.get(air, "#无")
                cells += f'<c r="AZ{row}" t="inlineStr"><is><t>{excluded}</t></is></c>'
            columns[idx].append(f'<row r="{row}">{cells}</row>')
    return [(len(c)+1,''.join(c).encode()) for c in columns]


def populate_reference(content, payload, numbers):
    output=BytesIO()
    sheets = [f'xl/worksheets/sheet{n}.xml' for n in numbers]
    replacements=dict(zip(sheets, _lookup_xml(payload)))
    with ZipFile(BytesIO(content)) as source, ZipFile(output,'w') as target:
        for entry in source.infolist():
            data=source.read(entry)
            if entry.filename in replacements:
                size,rows=replacements[entry.filename]
                col = 'BI' if entry.filename == sheets[1] else 'N'
                data=data.replace(f'ref="A1:{col}1"'.encode(),f'ref="A1:{col}{size}"'.encode()).replace(b'</sheetData>',rows+b'</sheetData>',1)
            target.writestr(entry,data)
    return output.getvalue()


@lru_cache(maxsize=8)
def _month_headers(asset, asset_revision, months):
    # Patch just the six header cells. A workbook save would drop formula caches
    # and could rewrite Excel note drawings and other independent workbook parts.
    worksheet="xl/worksheets/sheet1.xml"  # 审核表 in the bundled V3 asset.
    output=BytesIO()
    with ZipFile(asset) as source, ZipFile(output,"w") as result:
        for entry in source.infolist():
            content=source.read(entry)
            if entry.filename==worksheet:
                # The asset contains thousands of styled rows. Parse only the
                # header, retaining the worksheet's namespace declarations.
                end_of_header=content.index(b"</row>")+len(b"</row>")
                closing_tags=b"</sheetData></worksheet>"
                with minidom.parseString(content[:end_of_header]+closing_tags) as document:
                    ns=document.documentElement.namespaceURI
                    header=document.getElementsByTagNameNS(ns,"row")[0]
                    cells={c.getAttribute("r"):c for c in header.getElementsByTagNameNS(ns,"c")}
                    month_cols = "OPQRST" if asset == V4_1217_ASSET else "NOPQRS"
                    for column,month in zip(month_cols,months):
                        cell=cells[column+"1"]
                        cell.setAttribute("t","inlineStr")
                        for child in list(cell.childNodes):
                            cell.removeChild(child).unlink()
                        inline=document.createElementNS(ns,"is")
                        value=document.createElementNS(ns,"t")
                        value.appendChild(document.createTextNode(month+" 销量"))
                        inline.appendChild(value)
                        cell.appendChild(inline)
                    prefix=document.toxml(encoding="UTF-8").removesuffix(closing_tags)
                    content=prefix+content[end_of_header:]
            result.writestr(entry,content)
    return output.getvalue()
