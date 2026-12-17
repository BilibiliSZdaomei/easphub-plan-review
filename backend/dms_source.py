"""Read the European DMS export in place. A sales organisation is not a new SKU."""
import csv
import json
import re
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from io import TextIOWrapper
from pathlib import PurePosixPath
from shutil import copyfileobj
from tempfile import SpooledTemporaryFile
from zipfile import BadZipFile, ZipFile, LargeZipFile

from .numbers import serial
from .part_volumes import dms_volume, material_key

MIB = 1024 * 1024
MAX_EXPORT = 160 * MIB
FORMATS = {".csv", ".xls", ".xlsx"}
MAX_ROWS = 200_000
CODE, NAME, ORG = "物料编码", "DMS备件名称", "销售组织"


@dataclass(slots=True)
class Material:
    code: str
    name: str
    series: str
    grade: str
    hazard: str
    unit_cm3: str | None
    volume_source: str
    organizations: int
    digest: str
    payload: bytes


@dataclass(slots=True)
class Source:
    filename: str
    digest: str
    day: date
    rows: int
    items: dict[str, Material]


def unpack(payload):
    return json.loads(zlib.decompress(payload))


def material(records):
    rows = [records[k] for k in sorted(records)]
    row = rows[0]
    volume, source = None, ""
    for variant in rows:
        amount, origin = dms_volume(variant)
        if amount is not None:
            if volume is not None and amount != volume:
                raise ValueError(f"物料 {row[CODE]} 在不同销售组织的体积冲突，请核对")
            if not source or origin == "volume":
                volume, source = amount, origin
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    def values(field):
        return " / ".join(dict.fromkeys(v[field] for v in rows if v.get(field)))

    grade, hazard = values("ABC类别"), values("是否危险品")
    # Retain each original flag in the detail, but include every flagged SKU in the filter.
    if any(v.get("是否危险品", "").casefold() in {"是", "y", "1", "yes", "true"} for v in rows):
        hazard = "是"
    if len(grade) > 64 or len(hazard) > 64:
        raise ValueError(f"物料 {row[CODE]} 的分类或危险品标识过长")
    return Material(
        row[CODE], values(NAME), values("适用车系"), grade, hazard, serial(volume) if volume else None, source,
        len(records.keys() - {""}), sha256(raw).hexdigest(), zlib.compress(raw, 1),
    )


def csv_rows(stream):
    reader = csv.reader(stream, strict=True)
    for cells in reader:
        yield reader.line_num, cells


def group_rows(rows):
    _, cols = next(rows, (0, []))
    header = [value.strip() for value in cols]
    if not {CODE, NAME}.issubset(header):
        raise ValueError("请使用欧洲海外物料 DMS 汇总表，需包含「物料编码」和「DMS备件名称」")
    names = [h for h in header if h]
    if len(header) > 150 or len(set(names)) != len(names):
        raise ValueError("DMS 表头重复或超过 150 列")
    items = {}
    count = 0
    for line, cells in rows:
        if not cells or not any(c.strip() for c in cells):
            continue
        count += 1
        if count > MAX_ROWS:
            raise ValueError("单次导入不能超过 20 万行")
        if len(cells) != len(header):
            raise ValueError(f"第 {line} 行列数与表头不一致")
        # A supplied blank means no excluded mode. A missing column is unknown.
        row = {k: v.strip() for k, v in zip(header, cells) if k and (v.strip() or k == "不可运输方式")}
        key = material_key(row.get(CODE))
        if not key or len(key) > 255 or not row.get(NAME):
            raise ValueError(f"第 {line} 行缺少物料编码、名称或编码过长")
        org = row.get(ORG, "")
        prior = items.get(key)
        group = {r.get(ORG, ""): r for r in unpack(prior.payload)} if prior else {}
        if org in group and group[org] != row:
            raise ValueError(f"第 {line} 行 · 同一销售组织的物料 {row[CODE]} 内容冲突")
        group[org] = row
        items[key] = material(group)
    if not items:
        raise ValueError("DMS 文件没有物料记录")
    return count, items


@contextmanager
def export_stream(file, filename):
    file.seek(0)
    if not filename.lower().endswith(".zip"):
        yield file, filename
        return
    with ZipFile(file, metadata_encoding="gb18030") as book:
        candidates = []
        for entry in book.infolist():
            path = PurePosixPath(entry.filename.replace("\\", "/"))
            if (path.suffix.lower() in FORMATS and "__MACOSX" not in path.parts
                    and not path.name.startswith(("._", "~$")) and not entry.is_dir()):
                candidates.append(entry)
        if len(candidates) > 1:
            named = [entry for entry in candidates if "欧洲海外物料dms系统情况汇总" in
                     re.sub(r"\s", "", PurePosixPath(entry.filename.replace("\\", "/")).name).casefold()]
            if len(named) == 1:
                candidates = named
        if len(candidates) != 1:
            raise ValueError("压缩包中请保留一份 DMS 汇总表（CSV、XLS 或 XLSX），可放在子目录内")
        source = candidates[0]
        if source.flag_bits & 1 or source.file_size > MAX_EXPORT:
            raise ValueError("请提供未加密且解压后不超过 160 MiB 的 DMS 汇总表")
        with book.open(source) as stream:
            name = PurePosixPath(source.filename.replace("\\", "/")).name
            if name.lower().endswith(".xlsx"):
                # A workbook is itself a ZIP. Seek locally instead of repeatedly inflating the outer file.
                with SpooledTemporaryFile(max_size=8 * MIB) as workbook:
                    copyfileobj(stream, workbook, length=MIB)
                    workbook.seek(0)
                    yield workbook, name
            else:
                yield stream, name


def read_rows(stream, name):
    suffix = PurePosixPath(name).suffix.lower()
    if suffix != ".csv":
        from .dms_excel import workbook_rows
        from contextlib import closing

        with closing(workbook_rows(stream, suffix, {CODE, NAME})) as rows:
            return group_rows(rows)
    for encoding in ("utf-8-sig", "gb18030"):
        stream.seek(0)
        text = TextIOWrapper(stream, encoding=encoding, newline="")
        try:
            return group_rows(csv_rows(text))
        except UnicodeDecodeError:
            if encoding == "gb18030":
                raise ValueError("CSV 编码无法识别，请使用 UTF-8 或 GB18030") from None
        finally:
            text.detach()


def file_day(filename):
    for match in re.finditer(r"(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)", filename):
        try:
            return date(*map(int, match.groups()))
        except ValueError:
            continue
    return None


def read_source(file, filename, effective_on=None):
    filename = PurePosixPath(filename.replace("\\", "/")).name
    if len(filename) > 255 or PurePosixPath(filename).suffix.lower() not in FORMATS | {".zip"}:
        raise ValueError("请选择 DMS 导出的 ZIP、CSV、XLS 或 XLSX 文件")
    digest = sha256()
    size = 0
    file.seek(0)
    while chunk := file.read(MIB):
        size += len(chunk)
        if size > 64 * MIB:
            raise ValueError("文件超过 64 MiB，请压缩后上传")
        digest.update(chunk)
    try:
        with export_stream(file, filename) as (stream, inner):
            day = effective_on or file_day(inner) or file_day(filename)
            if not day:
                raise ValueError("未能从文件名识别日期，请选择数据生效日")
            rows, items = read_rows(stream, inner)
            return Source(filename, digest.hexdigest(), day, rows, items)
    except (BadZipFile, LargeZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError, UnicodeError, csv.Error) as exc:
        raise ValueError("无法读取 DMS 文件，请检查文件是否完整") from exc
