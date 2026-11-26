import json
from pathlib import Path

from ymtools.src import const
from ymtools.src.abf._model import DEFAULT_GLYPH_CODEPOINT, AbfModel, AtlasInfo, FontInfo, GlyphInfo
from ymtools.src.abf.abf import ABF
from ymtools.src.abf.exceptions import AbfJsonException
from ymtools.src.apkidx.structure._validator import raise_if_invalid

__all__ = ["build_json", "make_model", "dump_model", "read_model"]


"""
json 형식 정리
- 테이블 헤더의 SIGNATURE, TABLE_SIZE, CHILD_OFS와 패딩은 파일 구조에서 정해지는 값이므로 담지 않는다
- font: BFNTHDET의 값. unknown_2, unknown_4는 hex 문자열
- atlas: BFNTHCMN과 BFNTPINF의 값. unknown_1은 hex 문자열
- glyphs: 파일에 저장된 순서대로 글자마다 한 줄씩 적는다. char는 보기 위한 값이며 codepoint가 0xFFFFFFFF인 기본 글리프는 null
    - abf-build는 char를 읽지 않는다
"""

# characters that are written as a unicode escape even if they are valid in json, because they can break the lines of an editor
_ESCAPED_CHARS = "".join(chr(c) for c in (0x7F, 0x85, 0x2028, 0x2029))


def build_json(abf: ABF) -> str:
    return dump_model(make_model(abf))


def make_model(abf: ABF) -> AbfModel:
    hdet = abf.get_hdet()
    hcmn = abf.get_hcmn()
    pinf = abf.get_pinf()

    return AbfModel(
        font=FontInfo(
            name=hdet.font_name,
            size=hdet.FONT_SIZE,
            line_base=hdet.LINE_BASE,
            unknown_1=hdet.unknown_1,
            unknown_2=hdet.unknown_2,
            unknown_3=hdet.unknown_3,
            unknown_4=hdet.unknown_4,
        ),
        atlas=AtlasInfo(
            name=pinf.atlas_name,
            count=hcmn.ATLAS_COUNT,
            width=hcmn.ATLAS_WIDTH,
            height=hcmn.ATLAS_HEIGHT,
            unknown_1=hcmn.unknown_1,
        ),
        glyphs=[GlyphInfo(
            codepoint=glyph.CODEPOINT,
            x=glyph.X,
            y=glyph.Y,
            w=glyph.W,
            h=glyph.H,
            offset_x=glyph.OFFSET_X,
            offset_y=glyph.OFFSET_Y,
            advance=glyph.ADVANCE,
            atlas_index=glyph.ATLAS_INDEX,
            unknown_1=glyph.unknown_1,
        ) for glyph in abf.get_glyph_list()],
    )


def dump_model(model: AbfModel) -> str:
    font = model.font
    atlas = model.atlas

    head = json.dumps({
        "version": 1,
        "tool_version": const.VERSION,
        "font": {
            "name": font.name,
            "size": font.size,
            "line_base": font.line_base,
            "unknown_1": font.unknown_1,
            "unknown_2": font.unknown_2.hex(),
            "unknown_3": font.unknown_3,
            "unknown_4": font.unknown_4.hex(),
        },
        "atlas": {
            "name": atlas.name,
            "count": atlas.count,
            "width": atlas.width,
            "height": atlas.height,
            "unknown_1": atlas.unknown_1.hex(),
        },
    }, indent=2, ensure_ascii=False)

    # one line for a glyph, because there are thousands of them
    lines: list[str] = []
    for glyph in model.glyphs:
        line = json.dumps({
            "codepoint": glyph.codepoint,
            "char": None if glyph.codepoint == DEFAULT_GLYPH_CODEPOINT else chr(glyph.codepoint),
            "x": glyph.x,
            "y": glyph.y,
            "w": glyph.w,
            "h": glyph.h,
            "offset_x": glyph.offset_x,
            "offset_y": glyph.offset_y,
            "advance": glyph.advance,
            "atlas_index": glyph.atlas_index,
            "unknown_1": glyph.unknown_1,
        }, ensure_ascii=False)
        for ch in _ESCAPED_CHARS:
            line = line.replace(ch, f"\\u{ord(ch):04x}")
        lines.append("    " + line)

    # insert the glyph list before the closing brace
    return head[:-2] + ',\n  "glyphs": [\n' + ",\n".join(lines) + "\n  ]\n}\n"


def read_model(path: Path) -> AbfModel:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise_if_invalid([f"Failed to read the json file '{path}' ({type(e).__name__}: {e})"], AbfJsonException)
        raise  # unreachable, raise_if_invalid() always raises here

    violations: list[str] = []

    def get_dict(parent: object, key: str) -> dict:
        value = parent.get(key) if isinstance(parent, dict) else None
        if not isinstance(value, dict):
            violations.append(f"{key} must be an object")
            return {}
        return value

    def get_int(parent: dict, key: str, label: str, lo: int, hi: int) -> int:
        value = parent.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            violations.append(f"{label}.{key} must be an integer between {lo} and {hi}, current: {value!r}")
            return lo
        return value

    def get_str(parent: dict, key: str, label: str) -> str:
        value = parent.get(key)
        if not isinstance(value, str):
            violations.append(f"{label}.{key} must be a string, current: {value!r}")
            return ""
        return value

    def get_hex(parent: dict, key: str, label: str, size: int) -> bytes:
        value = parent.get(key)
        try:
            raw = bytes.fromhex(value) if isinstance(value, str) else None
        except ValueError:
            raw = None
        if raw is None or len(raw) != size:
            violations.append(f"{label}.{key} must be a hex string of {size} bytes, current: {value!r}")
            return bytes(size)
        return raw

    version = data.get("version") if isinstance(data, dict) else None
    if version != 1:
        raise_if_invalid([f"version must be 1, current: {version!r}"], AbfJsonException)

    font_obj = get_dict(data, "font")
    font = FontInfo(
        name=get_str(font_obj, "name", "font"),
        size=get_int(font_obj, "size", "font", 1, 0xFFFF),
        line_base=get_int(font_obj, "line_base", "font", 0, 0xFFFF),
        unknown_1=get_int(font_obj, "unknown_1", "font", 0, 0xFFFF),
        unknown_2=get_hex(font_obj, "unknown_2", "font", 8),
        unknown_3=get_int(font_obj, "unknown_3", "font", 0, 0xFFFF),
        unknown_4=get_hex(font_obj, "unknown_4", "font", 16),
    )

    atlas_obj = get_dict(data, "atlas")
    atlas = AtlasInfo(
        name=get_str(atlas_obj, "name", "atlas"),
        count=get_int(atlas_obj, "count", "atlas", 1, 1),  # only a single atlas is supported
        width=get_int(atlas_obj, "width", "atlas", 1, 0xFFFF),
        height=get_int(atlas_obj, "height", "atlas", 1, 0xFFFF),
        unknown_1=get_hex(atlas_obj, "unknown_1", "atlas", 22),
    )

    glyphs: list[GlyphInfo] = []
    glyph_list = data.get("glyphs")
    if not isinstance(glyph_list, list):
        violations.append("glyphs must be an array")
        glyph_list = []
    for i, obj in enumerate(glyph_list):
        label = f"glyphs[{i}]"
        if not isinstance(obj, dict):
            violations.append(f"{label} must be an object")
            continue
        glyphs.append(GlyphInfo(
            codepoint=get_int(obj, "codepoint", label, 0, 0xFFFFFFFF),
            x=get_int(obj, "x", label, 0, 0xFFFF),
            y=get_int(obj, "y", label, 0, 0xFFFF),
            w=get_int(obj, "w", label, 0, 0xFFFF),
            h=get_int(obj, "h", label, 0, 0xFFFF),
            offset_x=get_int(obj, "offset_x", label, -0x8000, 0x7FFF),
            offset_y=get_int(obj, "offset_y", label, -0x8000, 0x7FFF),
            advance=get_int(obj, "advance", label, 0, 0xFFFF),
            atlas_index=get_int(obj, "atlas_index", label, 0, 0xFF),
            unknown_1=get_int(obj, "unknown_1", label, 0, 0xFF),
        ))
        if len(violations) > 50:  # do not flood the log
            violations.append("Too many violations, the rest are omitted")
            break

    raise_if_invalid(violations, AbfJsonException)
    return AbfModel(font=font, atlas=atlas, glyphs=glyphs)
