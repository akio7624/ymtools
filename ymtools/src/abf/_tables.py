from dataclasses import dataclass

from ymtools.src.typealias.ctype import uchar, uint16, uint32

HEADER_SIZE = 16  # SIGNATURE + TABLE_SIZE + CHILD_OFS
GLYPH_SIZE = 32


def _cstr(data: bytes) -> bytes:
    return data.split(b"\x00", 1)[0]


@dataclass(slots=True)
class ABF_TABLE_HEADER:
    SIGNATURE: bytes
    TABLE_SIZE: uint32
    CHILD_OFS: uint32


@dataclass(slots=True)
class ABF_ENDIBIGE(ABF_TABLE_HEADER):
    pass


@dataclass(slots=True)
class ABF_BFNTHEAD(ABF_TABLE_HEADER):
    unknown_1: bytes


@dataclass(slots=True)
class ABF_BFNTHDET(ABF_TABLE_HEADER):
    unknown_1: uint16
    FONT_SIZE: uint16
    unknown_2: bytes
    unknown_3: uint16
    LINE_BASE: uint16
    unknown_4: bytes
    FONT_NAME: bytes

    @property
    def font_name(self) -> str:
        return _cstr(self.FONT_NAME).decode("utf-8", errors="replace")


@dataclass(slots=True)
class ABF_BFNTHCMN(ABF_TABLE_HEADER):
    GLYPH_COUNT: uint32
    ATLAS_COUNT: uint16
    ATLAS_WIDTH: uint16
    ATLAS_HEIGHT: uint16
    unknown_1: bytes


@dataclass(slots=True)
class ABF_BFNTPBLK(ABF_TABLE_HEADER):
    pass


@dataclass(slots=True)
class ABF_BFNTPINF(ABF_TABLE_HEADER):
    ATLAS_NAME: bytes

    @property
    def atlas_name(self) -> str:
        return _cstr(self.ATLAS_NAME).decode("utf-8", errors="replace")


@dataclass(slots=True)
class ABF_GLYPH:
    CODEPOINT: uint32
    X: uint16
    Y: uint16
    W: uint16
    H: uint16
    OFFSET_X: int
    OFFSET_Y: int
    ADVANCE: uint16
    ATLAS_INDEX: uchar
    unknown_1: uchar
    GLYPH_PAD: bytes


@dataclass(slots=True)
class ABF_BFNTCBLK(ABF_TABLE_HEADER):
    GLYPH_LIST: list[ABF_GLYPH]


@dataclass(slots=True)
class ABF_GENEEOF(ABF_TABLE_HEADER):
    pass
