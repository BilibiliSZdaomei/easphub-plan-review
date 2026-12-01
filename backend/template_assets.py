from pathlib import Path
from functools import lru_cache
from io import BytesIO
import json
from xml.dom import minidom
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .periods import previous_sales_months
from .workbook_language import english_workbook


_DIRECTORY = Path(__file__).parent / "templates"
WORKBOOK_TEMPLATES = {
    "v3": (_DIRECTORY / "plan-review-v3.xlsx", "计划审核V3模板.xlsx"),
    "v3_1130": (_DIRECTORY / "plan-review-v3-1130.xlsx", "计划审核V3-1130模板.xlsx"),
    "plan": (_DIRECTORY / "replenishment-plan.xlsx", "补货计划模板.xlsx"),
    "v2": (_DIRECTORY / "plan-review-v2.xlsx", "计划审核V2模板.xlsx"),
}


def dated_v3_template(period, lang="zh", package=None):
    new_layout = package is not None and package.get('v3_revision') == '2026-11-30'
    asset,_=WORKBOOK_TEMPLATES["v3_1130" if new_layout else "v3"]
    months = previous_sales_months(period)
    if new_layout:
        # Only the categories, thresholds and approved type exceptions used by Excel leave the server.
        config = {k: package[k] for k in ('params','keywords','overrides') if k in package}
        return _configured_1130(asset, asset.stat().st_mtime_ns, months, lang, json.dumps(config, sort_keys=True))
    render = english_workbook if lang == "en" else _month_headers
    return render(asset,asset.stat().st_mtime_ns,months)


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
            if entry.filename == 'xl/worksheets/sheet3.xml' and 'keywords' in config:
                data = _configured_rules(data, config)
            elif entry.filename == 'xl/worksheets/sheet1.xml' and 'keywords' in config:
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
    for idx, key in enumerate(_PARAMETER_ROWS, 3):
        changes.setdefault(idx, {})['H'] = config['params'][key]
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
                    for column,month in zip("NOPQRS",months):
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
