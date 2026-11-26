import struct
from io import BytesIO

from ymtools.src.abf._tables import (
    ABF_BFNTCBLK, ABF_BFNTHCMN, ABF_BFNTHDET, ABF_BFNTHEAD, ABF_BFNTPBLK, ABF_BFNTPINF, ABF_ENDIBIGE, ABF_GENEEOF, ABF_TABLE_HEADER,
    GLYPH_SIZE,
)

__all__ = ["make_endibige", "make_bfnthead", "make_bfnthdet", "make_bfnthcmn", "make_bfntpblk", "make_bfntpinf", "make_bfntcblk", "make_geneeof"]


"""
주어진 테이블 객체를 실제 바이너리로 변환한다
여기 넘어오는 객체는 지연 계산이 필요한 필드들의 계산이 완료된 것들이어야함
abf 파일의 값은 빅 엔디언이다
"""

_HEADER = struct.Struct(">8sII")
_GLYPH = struct.Struct(">I4HhhH2B12s")


def _write_header(table: BytesIO, obj: ABF_TABLE_HEADER) -> None:
    table.write(_HEADER.pack(obj.SIGNATURE, obj.TABLE_SIZE, obj.CHILD_OFS))


def make_endibige(obj: ABF_ENDIBIGE) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"ENDIBIGE"

    _write_header(table, obj)
    return table.getvalue()


def make_bfnthead(obj: ABF_BFNTHEAD) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"BFNTHEAD"
    assert len(obj.unknown_1) == 16

    _write_header(table, obj)
    table.write(obj.unknown_1)
    return table.getvalue()


def make_bfnthdet(obj: ABF_BFNTHDET) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"BFNTHDET"
    assert len(obj.unknown_2) == 8 and len(obj.unknown_4) == 16 and len(obj.FONT_NAME) == 32

    _write_header(table, obj)
    table.write(obj.unknown_1.to_bytes(2, byteorder="big"))
    table.write(obj.FONT_SIZE.to_bytes(2, byteorder="big"))
    table.write(obj.unknown_2)
    table.write(obj.unknown_3.to_bytes(2, byteorder="big"))
    table.write(obj.LINE_BASE.to_bytes(2, byteorder="big"))
    table.write(obj.unknown_4)
    table.write(obj.FONT_NAME)
    return table.getvalue()


def make_bfnthcmn(obj: ABF_BFNTHCMN) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"BFNTHCMN"
    assert len(obj.unknown_1) == 22

    _write_header(table, obj)
    table.write(obj.GLYPH_COUNT.to_bytes(4, byteorder="big"))
    table.write(obj.ATLAS_COUNT.to_bytes(2, byteorder="big"))
    table.write(obj.ATLAS_WIDTH.to_bytes(2, byteorder="big"))
    table.write(obj.ATLAS_HEIGHT.to_bytes(2, byteorder="big"))
    table.write(obj.unknown_1)
    return table.getvalue()


def make_bfntpblk(obj: ABF_BFNTPBLK) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"BFNTPBLK"

    _write_header(table, obj)
    return table.getvalue()


def make_bfntpinf(obj: ABF_BFNTPINF) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"BFNTPINF"
    assert len(obj.ATLAS_NAME) == 32

    _write_header(table, obj)
    table.write(obj.ATLAS_NAME)
    return table.getvalue()


def make_bfntcblk(obj: ABF_BFNTCBLK) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"BFNTCBLK"
    assert obj.TABLE_SIZE == GLYPH_SIZE * len(obj.GLYPH_LIST)

    _write_header(table, obj)
    for glyph in obj.GLYPH_LIST:
        assert len(glyph.GLYPH_PAD) == 12
        table.write(_GLYPH.pack(
            glyph.CODEPOINT, glyph.X, glyph.Y, glyph.W, glyph.H, glyph.OFFSET_X, glyph.OFFSET_Y, glyph.ADVANCE, glyph.ATLAS_INDEX, glyph.unknown_1,
            glyph.GLYPH_PAD,
        ))
    return table.getvalue()


def make_geneeof(obj: ABF_GENEEOF) -> bytes:
    table: BytesIO = BytesIO()
    assert obj.SIGNATURE == b"GENEEOF "

    _write_header(table, obj)
    return table.getvalue()
