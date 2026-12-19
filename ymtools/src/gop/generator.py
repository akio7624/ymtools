import json
import logging
import struct
from pathlib import Path

from openpyxl import load_workbook

from ymtools.src.apkidx.structure._validator import raise_if_invalid
from ymtools.src.apkidx.structure.utils import get_align16_count, get_align16_size
from ymtools.src.gop._txt import NULL_MARK
from ymtools.src.gop.column_types import COLUMN_TYPES, KIND_BOOL, KIND_FLOAT, KIND_INT, KIND_STRING, KIND_VEC_FLOAT, KIND_VEC_INT, ColumnType
from ymtools.src.gop.exceptions import GopGenException
from ymtools.src.gop.gop import GOP
from ymtools.src.gop.utils import MetaNode

log = logging.getLogger(__name__)


"""
gop 생성 과정 정리
1. gop-dump가 만든 xlsx를 읽는다(GDAT, GREC, GMAT, GFIN 시트가 모두 있어야 한다)
2. GREC로 컬럼 정보를, GDAT로 레코드를, GMAT로 메타데이터 트리를, GFIN으로 버전을 얻는다
3. 문자열 테이블(GENESTRT)을 만든다. 순서는 원본 gop와 같다
    - 첫 문자열은 빈 문자열, 다음은 컬럼 이름, 그 다음은 레코드의 문자열(행 순서, 컬럼 순서)
    - 마지막은 메타데이터 트리의 문자열(노드 이름, 그 노드의 값, 자식 노드 순서로 깊이 우선)
    - 같은 문자열은 하나로 합친다
4. 각 테이블(GFIN, GMET, GREC, GENESTRT, GDAT, GENEEOF)을 순서대로 바이너리로 만든다
    - 테이블 크기는 헤더(16바이트)를 뺀 본문 크기를 16바이트로 정렬한 값이다
    - GDAT의 INDEX_LIST는 레코드의 SelfId(UTF-8 바이트)로 정렬한 행 번호이다
5. 임시 파일에 쓰고, GOP.read_gop()으로 구조를 검증한 뒤 출력 파일로 이름을 바꾼다(중간에 실패하면 지워져야함)
6. 끝

GFIN의 unknown 값은 xlsx에 없으므로 원본 gop에서 항상 같았던 값(1, 0, 0)을 쓴다.
컬럼에 속하지 않는 레코드의 빈 바이트(패딩)는 0으로 채운다.
"""

MAX_REPORTED_VIOLATIONS = 100
GFIN_UNKNOWN = (1, 0, 0)
INT_RANGES = {"b": (-(2 ** 7), 2 ** 7 - 1), "h": (-(2 ** 15), 2 ** 15 - 1), "i": (-(2 ** 31), 2 ** 31 - 1), "B": (0, 2 ** 8 - 1), "H": (0, 2 ** 16 - 1), "I": (0, 2 ** 32 - 1)}


class _StringPool:
    def __init__(self) -> None:
        self.strings: list[str] = []
        self._index: dict[str, int] = {}
        self.get("")  # index 0 is always the empty string

    def get(self, s: str) -> int:
        idx = self._index.get(s)
        if idx is None:
            idx = len(self.strings)
            self._index[s] = idx
            self.strings.append(s)
        return idx


class GopGenerator:
    def __init__(self, input_path: Path, output_path: Path) -> None:
        self.INPUT_PATH = input_path
        self.OUTPUT_PATH = output_path
        self.TEMP_PATH = output_path.with_name(output_path.name + ".tmp")

    def run(self) -> int:
        log.info("GopGenerator starting")

        if not self.INPUT_PATH.is_file():
            raise_if_invalid([f"File not found: {self.INPUT_PATH}"], GopGenException)
        if not self.INPUT_PATH.name.endswith(".xlsx"):
            raise_if_invalid([f"This is not xlsx file: {self.INPUT_PATH}"], GopGenException)
        if self.OUTPUT_PATH.resolve() == self.INPUT_PATH.resolve():
            raise_if_invalid([f"The output path must not be the same as the input path: {self.INPUT_PATH}"], GopGenException)

        log.info(f"Read xlsx: {self.INPUT_PATH}")
        wb = load_workbook(self.INPUT_PATH, data_only=True)
        for sheet_name in ("GDAT", "GREC", "GMAT", "GFIN"):
            if sheet_name not in wb.sheetnames:
                raise_if_invalid([f"The sheet '{sheet_name}' is not found in {self.INPUT_PATH}"], GopGenException)

        violations: list[str] = []
        columns = self._read_columns(wb["GREC"], violations)
        raise_if_invalid(violations, GopGenException)

        gdat = wb["GDAT"]
        header = [gdat.cell(1, c).value for c in range(1, len(columns) + 1)]
        if [c[0] for c in columns] != header:
            violations.append("The column names of GREC and the header of GDAT are different")
        raise_if_invalid(violations, GopGenException)

        root = self._read_meta(wb["GMAT"], violations)
        version = wb["GFIN"].cell(1, 2).value
        if wb["GFIN"].cell(1, 1).value != "version" or not isinstance(version, int):
            violations.append("GFIN must have 'version' in A1 and its integer value in B1")
        raise_if_invalid(violations, GopGenException)

        record_size = max(offset + size for _, _, offset, size, _ in columns)
        record_size += (-record_size) & 3  # a multiple of 4
        for name, _, offset, size, _ in columns:
            if offset + size > record_size or size <= 0:
                violations.append(f"The column '{name}' (offset: {offset}, size: {size}) is out of the record")
        raise_if_invalid(violations, GopGenException)

        pool = _StringPool()
        name_idx = [pool.get(name) for name, _, _, _, _ in columns]

        log.info("Convert records")
        records: list[bytes] = []
        row_last = max((r for r in range(2, gdat.max_row + 1) if any(gdat.cell(r, c).value is not None for c in range(1, len(columns) + 1))), default=1)
        for r in range(2, row_last + 1):
            record = bytearray(record_size)
            for c, (name, type_id, offset, size, _) in enumerate(columns, 1):
                try:
                    record[offset:offset + size] = self._encode(type_id, size, gdat.cell(r, c).value, pool)
                except (ValueError, TypeError, struct.error, OverflowError) as e:
                    violations.append(f"GDAT row {r} column '{name}': {e}")
            records.append(bytes(record))
        if len(violations) > MAX_REPORTED_VIOLATIONS:
            violations = violations[:MAX_REPORTED_VIOLATIONS] + [f"... and {len(violations) - MAX_REPORTED_VIOLATIONS} more"]
        raise_if_invalid(violations, GopGenException)

        log.info("Make tables")
        data = self._make_gop(version, columns, name_idx, root, records, record_size, pool)

        self.OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.TEMP_PATH.write_bytes(data)
            GOP.read_gop(self.TEMP_PATH)  # validates the structure
            self.TEMP_PATH.replace(self.OUTPUT_PATH)
        except OSError as e:
            self.TEMP_PATH.unlink(missing_ok=True)
            raise_if_invalid([f"Cannot write {self.OUTPUT_PATH} ({e})"], GopGenException)
        except BaseException:
            self.TEMP_PATH.unlink(missing_ok=True)
            raise

        log.info("GopGenerator finished: %s", self.OUTPUT_PATH)
        return 0

    # ====================== xlsx ======================
    @staticmethod
    def _read_columns(grec, violations: list[str]) -> list[tuple[str, int, int, int, int]]:
        """name, type id, offset, size, lang"""
        columns: list[tuple[str, int, int, int, int]] = []
        for r in range(2, grec.max_row + 1):
            row = [grec.cell(r, c).value for c in range(1, 7)]
            if row[0] is None:
                break
            name, _, type_id, offset, size, lang = row
            if not all(isinstance(v, int) for v in (type_id, offset, size, lang)):
                violations.append(f"GREC row {r}: TypeId, Offset, Size and Lang must be integers")
                continue
            columns.append((str(name), type_id, offset, size, lang))
        if not columns:
            violations.append("GREC has no column")
        return columns

    @staticmethod
    def _read_meta(gmat, violations: list[str]) -> MetaNode:
        root: MetaNode | None = None
        stack: list[MetaNode] = []
        for r in range(1, gmat.max_row + 1):
            for c in range(1, 5):
                name = gmat.cell(r, c).value
                if name is None:
                    continue
                node = MetaNode(name=str(name), items=[])
                depth = c - 1
                if depth == 0:
                    root = node
                    stack = [node]
                elif depth > len(stack):
                    violations.append(f"GMAT {gmat.cell(r, c).coordinate}: the node '{name}' has no parent")
                else:
                    del stack[depth:]
                    stack[-1].items.append(node)
                    stack.append(node)
            if gmat.cell(r, 5).value == "=" and stack:
                try:
                    values = json.loads(gmat.cell(r, 6).value or "[]")
                    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                        raise ValueError
                except (ValueError, TypeError):
                    violations.append(f"GMAT F{r}: must be a JSON array of strings")
                    continue
                stack[-1].items.extend(values)
        if root is None:
            violations.append("GMAT has no node")
            root = MetaNode(name="", items=[])
        return root

    # ====================== cells ======================
    @staticmethod
    def _encode(type_id: int, size: int, value: object, pool: _StringPool) -> bytes:
        col_type: ColumnType | None = COLUMN_TYPES.get(type_id)
        if col_type is None:  # unknown type: hex bytes
            raw = bytes.fromhex(str(value).strip())
            if len(raw) != size:
                raise ValueError(f"must have {size} byte(s), current: {len(raw)}")
            return raw

        st = struct.Struct("<" + col_type.FMT)
        if col_type.KIND == KIND_STRING:
            if value == NULL_MARK:
                return st.pack(-1)
            return st.pack(pool.get("" if value is None else str(value)))
        if col_type.KIND == KIND_BOOL:
            if value not in (True, False, 0, 1):
                raise ValueError(f"must be true or false, current: {value!r}")
            return st.pack(1 if value else 0)
        if col_type.KIND == KIND_INT:
            return st.pack(GopGenerator._to_int(value, col_type.FMT, col_type.NAME))
        if col_type.KIND == KIND_FLOAT:
            return st.pack(GopGenerator._to_float(value))

        count = int(col_type.FMT[:-1])
        items = json.loads(value) if isinstance(value, str) else None
        if not isinstance(items, list) or len(items) != count:
            raise ValueError(f"must be a JSON array of {count} number(s), current: {value!r}")
        if col_type.KIND == KIND_VEC_INT:
            return st.pack(*[GopGenerator._to_int(v, col_type.FMT[-1], col_type.NAME) for v in items])
        return st.pack(*[GopGenerator._to_float(v) for v in items])

    @staticmethod
    def _to_int(value: object, fmt: str, type_name: str) -> int:
        if isinstance(value, float) and value.is_integer():
            value = int(value)  # 170.0 is read back as 170
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"must be an integer, current: {value!r}")
        low, high = INT_RANGES[fmt]
        if not low <= value <= high:
            raise ValueError(f"{type_name} must be between {low} and {high}, current: {value}")
        return value

    @staticmethod
    def _to_float(value: object) -> float:
        if isinstance(value, str):
            return float(value)  # nan, inf, -inf
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"must be a number, current: {value!r}")
        return float(value)

    # ====================== tables ======================
    @staticmethod
    def _make_gop(version: int, columns, name_idx: list[int], root: MetaNode, records: list[bytes], record_size: int, pool: _StringPool) -> bytes:
        # ---- strings of the records are already in the pool. the strings of the metadata tree come last
        nodes: list[MetaNode] = []
        node_name: dict[int, int] = {}
        node_values: dict[int, list[int | MetaNode]] = {}

        def visit(node: MetaNode) -> None:
            nodes.append(node)
            node_name[id(node)] = pool.get(node.name)
            items: list[int | MetaNode] = []
            for item in node.items:
                if isinstance(item, MetaNode):
                    items.append(item)
                    visit(item)
                else:
                    items.append(pool.get(item))
            node_values[id(node)] = items

        visit(root)

        if len(pool.strings) > 0xFFFF:
            raise_if_invalid([f"There are too many strings for gop: {len(pool.strings)}"], GopGenException)

        # ---- GFIN
        gfin = b"GOP GFIN" + struct.pack("<Q", 16) + struct.pack("<4I", version, *GFIN_UNKNOWN)

        # ---- GMET
        node_ofs: dict[int, int] = {}
        ofs = 0
        for node in nodes:
            node_ofs[id(node)] = ofs
            ofs += 4 + 4 * len(node.items)
        body = bytearray()
        for node in nodes:
            items = node_values[id(node)]
            body += struct.pack("<HH", node_name[id(node)], len(items))
            for item in items:
                body += struct.pack("<HH", 1, node_ofs[id(item)]) if isinstance(item, MetaNode) else struct.pack("<HH", 0, item)
        body += bytes(get_align16_count(len(body)))
        gmet = b"GOP GMET" + struct.pack("<Q", len(body)) + bytes(body)

        # ---- GREC
        body = bytearray(struct.pack("<I", len(columns)))
        for (_, type_id, offset, _, lang), idx in zip(columns, name_idx):
            body += struct.pack("<IIHH", type_id, offset, idx, lang)
        body += bytes(get_align16_count(len(body)))
        grec = b"GOP GREC" + struct.pack("<Q", len(body)) + bytes(body)

        # ---- GENESTRT
        encoded = [s.encode("utf-8") + b"\x00" for s in pool.strings]
        string_ofs_list: list[int] = []
        total = 0
        for e in encoded:
            string_ofs_list.append(total)
            total += len(e)
        string_ofs_list.append(total)  # unlike apk it has one more element for the size of string_list
        string_list_ofs = get_align16_size(16 + 4 * len(string_ofs_list))
        table_size = get_align16_size(string_list_ofs + total)
        body = bytearray(struct.pack("<4I", len(pool.strings), 16, string_list_ofs, table_size))
        body += struct.pack(f"<{len(string_ofs_list)}I", *string_ofs_list)
        body += bytes(string_list_ofs - len(body))
        body += b"".join(encoded)
        body += bytes(table_size - len(body))
        genestrt = b"GENESTRT" + struct.pack("<Q", table_size) + bytes(body)

        # ---- GDAT
        # INDEX_LIST is the row numbers sorted by the SelfId (the first column, a string)
        self_ids = [pool.strings[struct.unpack_from("<I", record, 0)[0]].encode("utf-8") for record in records]
        index_list = sorted(range(len(records)), key=lambda i: self_ids[i])
        record_list_ofs = get_align16_size(16 + 4 * len(records))
        table_size = get_align16_size(record_list_ofs + record_size * len(records))
        body = bytearray(struct.pack("<4I", record_size, len(records), 16, record_list_ofs))
        body += struct.pack(f"<{len(index_list)}I", *index_list)
        body += bytes(record_list_ofs - len(body))
        body += b"".join(records)
        body += bytes(table_size - len(body))
        gdat = b"GOP GDAT" + struct.pack("<Q", table_size) + bytes(body)

        # ---- GENEEOF
        geneeof = b"GENEEOF " + struct.pack("<Q", 0)

        return gfin + gmet + grec + genestrt + gdat + geneeof
