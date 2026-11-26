from dataclasses import dataclass

from ymtools.src.typealias.ctype import uchar, uint16, uint32

__all__ = ["FontInfo", "AtlasInfo", "GlyphInfo", "AbfModel", "DEFAULT_GLYPH_CODEPOINT"]


"""
abf-dump가 만들고 abf-build가 읽는 json의 내용이다. 형식은 _json.py 참고
테이블 헤더의 크기와 패딩처럼 파일 구조에서 정해지는 값은 담지 않는다
"""

DEFAULT_GLYPH_CODEPOINT = 0xFFFFFFFF  # the glyph for the characters that are not in the list


@dataclass(slots=True)
class FontInfo:
    name: str
    size: uint16
    line_base: uint16
    unknown_1: uint16
    unknown_2: bytes
    unknown_3: uint16
    unknown_4: bytes


@dataclass(slots=True)
class AtlasInfo:
    name: str
    count: uint16
    width: uint16
    height: uint16
    unknown_1: bytes


@dataclass(slots=True)
class GlyphInfo:
    codepoint: uint32
    x: uint16
    y: uint16
    w: uint16
    h: uint16
    offset_x: int
    offset_y: int
    advance: uint16
    atlas_index: uchar
    unknown_1: uchar


@dataclass(slots=True)
class AbfModel:
    font: FontInfo
    atlas: AtlasInfo
    glyphs: list[GlyphInfo]
