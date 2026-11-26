import struct

from ymtools.src.abf._tables import (
    ABF_BFNTCBLK, ABF_BFNTHCMN, ABF_BFNTHDET, ABF_BFNTHEAD, ABF_BFNTPBLK, ABF_BFNTPINF, ABF_ENDIBIGE, ABF_GENEEOF, ABF_GLYPH,
    GLYPH_SIZE,
)
from ymtools.src.binutils.BinaryReader import BinaryReader

__all__ = ["read_endibige", "read_bfnthead", "read_bfnthdet", "read_bfnthcmn", "read_bfntpblk", "read_bfntpinf", "read_bfntcblk", "read_geneeof"]


"""
abf 파일의 값은 빅 엔디언이다.
모든 테이블은 SIGNATURE(8), TABLE_SIZE(4), CHILD_OFS(4)의 16바이트 헤더로 시작한다.
BFNTPBLK는 하위 테이블인 BFNTPINF를 포함하지만 파일에서는 연속해 있으므로 별도의 테이블로 순서대로 읽는다.
패딩은 GLYPH만 검증을 위해 따로 보관한다.
"""

_HEADER = struct.Struct(">8sII")
_GLYPH = struct.Struct(">I4HhhH2B12s")


def read_endibige(br: BinaryReader) -> ABF_ENDIBIGE:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_ENDIBIGE(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
    )


def read_bfnthead(br: BinaryReader) -> ABF_BFNTHEAD:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_BFNTHEAD(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
        unknown_1=br.read_bytes(16),
    )


def read_bfnthdet(br: BinaryReader) -> ABF_BFNTHDET:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_BFNTHDET(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
        unknown_1=br.read_struct(struct.Struct(">H"))[0],
        FONT_SIZE=br.read_struct(struct.Struct(">H"))[0],
        unknown_2=br.read_bytes(8),
        unknown_3=br.read_struct(struct.Struct(">H"))[0],
        LINE_BASE=br.read_struct(struct.Struct(">H"))[0],
        unknown_4=br.read_bytes(16),
        FONT_NAME=br.read_bytes(32),
    )


def read_bfnthcmn(br: BinaryReader) -> ABF_BFNTHCMN:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_BFNTHCMN(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
        GLYPH_COUNT=br.read_struct(struct.Struct(">I"))[0],
        ATLAS_COUNT=br.read_struct(struct.Struct(">H"))[0],
        ATLAS_WIDTH=br.read_struct(struct.Struct(">H"))[0],
        ATLAS_HEIGHT=br.read_struct(struct.Struct(">H"))[0],
        unknown_1=br.read_bytes(22),
    )


def read_bfntpblk(br: BinaryReader) -> ABF_BFNTPBLK:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_BFNTPBLK(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
    )


def read_bfntpinf(br: BinaryReader) -> ABF_BFNTPINF:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_BFNTPINF(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
        ATLAS_NAME=br.read_bytes(32),
    )


def read_bfntcblk(br: BinaryReader) -> ABF_BFNTCBLK:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)

    # read the glyph list. if TABLE_SIZE is not a multiple of GLYPH_SIZE, the remainder is skipped and reported by the validator
    glyph_count = TABLE_SIZE // GLYPH_SIZE
    glyph_list: list[ABF_GLYPH] = []
    for tp in br.iter_struct(_GLYPH, glyph_count):
        CODEPOINT, X, Y, W, H, OFFSET_X, OFFSET_Y, ADVANCE, ATLAS_INDEX, unknown_1, GLYPH_PAD = tp

        glyph_list.append(ABF_GLYPH(
            CODEPOINT=CODEPOINT,
            X=X,
            Y=Y,
            W=W,
            H=H,
            OFFSET_X=OFFSET_X,
            OFFSET_Y=OFFSET_Y,
            ADVANCE=ADVANCE,
            ATLAS_INDEX=ATLAS_INDEX,
            unknown_1=unknown_1,
            GLYPH_PAD=GLYPH_PAD,
        ))
    br.skip(TABLE_SIZE - (GLYPH_SIZE * glyph_count))

    return ABF_BFNTCBLK(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
        GLYPH_LIST=glyph_list,
    )


def read_geneeof(br: BinaryReader) -> ABF_GENEEOF:
    SIGNATURE, TABLE_SIZE, CHILD_OFS = br.read_struct(_HEADER)
    return ABF_GENEEOF(
        SIGNATURE=SIGNATURE,
        TABLE_SIZE=TABLE_SIZE,
        CHILD_OFS=CHILD_OFS,
    )
