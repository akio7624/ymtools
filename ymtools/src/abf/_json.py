import json

from ymtools.src import const
from ymtools.src.abf._validator import DEFAULT_GLYPH_CODEPOINT
from ymtools.src.abf.abf import ABF

__all__ = ["build_json"]


"""
json 형식 정리
- 테이블 헤더의 SIGNATURE, TABLE_SIZE, CHILD_OFS와 패딩은 파일 구조에서 정해지는 값이므로 담지 않는다
- font: BFNTHDET의 값. unknown_2, unknown_4는 hex 문자열
- atlas: BFNTHCMN과 BFNTPINF의 값. unknown_1은 hex 문자열
- glyphs: 파일에 저장된 순서대로 글자마다 한 줄씩 적는다. char는 보기 위한 값이며 codepoint가 0xFFFFFFFF인 기본 글리프는 null
"""

# characters that are written as a unicode escape even if they are valid in json, because they can break the lines of an editor
_ESCAPED_CHARS = "".join(chr(c) for c in (0x7F, 0x85, 0x2028, 0x2029))


def build_json(abf: ABF) -> str:
    hdet = abf.get_hdet()
    hcmn = abf.get_hcmn()
    pinf = abf.get_pinf()

    head = json.dumps({
        "version": 1,
        "tool_version": const.VERSION,
        "font": {
            "name": hdet.font_name,
            "size": hdet.FONT_SIZE,
            "line_base": hdet.LINE_BASE,
            "unknown_1": hdet.unknown_1,
            "unknown_2": hdet.unknown_2.hex(),
            "unknown_3": hdet.unknown_3,
            "unknown_4": hdet.unknown_4.hex(),
        },
        "atlas": {
            "name": pinf.atlas_name,
            "count": hcmn.ATLAS_COUNT,
            "width": hcmn.ATLAS_WIDTH,
            "height": hcmn.ATLAS_HEIGHT,
            "unknown_1": hcmn.unknown_1.hex(),
        },
    }, indent=2, ensure_ascii=False)

    # one line for a glyph, because there are thousands of them
    lines: list[str] = []
    for glyph in abf.get_glyph_list():
        line = json.dumps({
            "codepoint": glyph.CODEPOINT,
            "char": None if glyph.CODEPOINT == DEFAULT_GLYPH_CODEPOINT else chr(glyph.CODEPOINT),
            "x": glyph.X,
            "y": glyph.Y,
            "w": glyph.W,
            "h": glyph.H,
            "offset_x": glyph.OFFSET_X,
            "offset_y": glyph.OFFSET_Y,
            "advance": glyph.ADVANCE,
            "atlas_index": glyph.ATLAS_INDEX,
            "unknown_1": glyph.unknown_1,
        }, ensure_ascii=False)
        for ch in _ESCAPED_CHARS:
            line = line.replace(ch, f"\\u{ord(ch):04x}")
        lines.append("    " + line)

    # insert the glyph list before the closing brace
    return head[:-2] + ',\n  "glyphs": [\n' + ",\n".join(lines) + "\n  ]\n}\n"
