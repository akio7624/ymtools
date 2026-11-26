import logging

from ymtools.src.abf._tables import (
    ABF_BFNTCBLK, ABF_BFNTHCMN, ABF_BFNTHDET, ABF_BFNTHEAD, ABF_BFNTPBLK, ABF_BFNTPINF, ABF_ENDIBIGE, ABF_GENEEOF, ABF_TABLE_HEADER,
    GLYPH_SIZE, HEADER_SIZE,
)
from ymtools.src.apkidx.structure.utils import sig_to_str

__all__ = ["validate_endibige", "validate_bfnthead", "validate_bfnthdet", "validate_bfnthcmn", "validate_bfntpblk", "validate_bfntpinf", "validate_bfntcblk", "validate_geneeof"]
log = logging.getLogger(__name__)

DEFAULT_GLYPH_CODEPOINT = 0xFFFFFFFF  # the glyph for the characters that are not in the list
HDET_SIZE = 64
HCMN_SIZE = 32
PINF_SIZE = 32


def _check_child_ofs(name: str, table: ABF_TABLE_HEADER, allowed: tuple[int, ...]) -> None:
    # the engine does not read CHILD_OFS of these tables, so only warn
    if table.CHILD_OFS not in allowed:
        log.warning("Value of %s.CHILD_OFS may be %s, current: %s", name, " or ".join(str(x) for x in allowed), table.CHILD_OFS)


def _validate_cstr(label: str, data: bytes, allow_empty: bool) -> list[str]:
    violations: list[str] = []
    value = data.split(b"\x00", 1)[0]
    if not value and not allow_empty:
        violations.append(f"{label} must not be empty")
    try:
        value.decode("utf-8")
    except UnicodeDecodeError:
        violations.append(f"{label} must be a utf-8 string")
    if any(data[len(value) + 1:]):
        violations.append(f"All bytes of {label} after the null terminator must be 0")
    return violations


def validate_endibige(endibige: ABF_ENDIBIGE) -> list[str]:
    violations: list[str] = []
    if endibige.SIGNATURE != b"ENDIBIGE":
        violations.append(f"ENDIBIGE.SIGNATURE must be 'ENDIBIGE', current: '{sig_to_str(endibige.SIGNATURE)}'")
    else:
        if endibige.TABLE_SIZE != 0:
            violations.append(f"Size of ENDIBIGE table must be 0, current: {endibige.TABLE_SIZE}")
        _check_child_ofs("ENDIBIGE", endibige, (0,))
    return violations


def validate_bfnthead(bfnthead: ABF_BFNTHEAD) -> list[str]:
    violations: list[str] = []
    if bfnthead.SIGNATURE != b"BFNTHEAD":
        violations.append(f"BFNTHEAD.SIGNATURE must be 'BFNTHEAD', current: '{sig_to_str(bfnthead.SIGNATURE)}'")
    else:
        if bfnthead.TABLE_SIZE != 16:
            violations.append(f"Size of BFNTHEAD table must be 16, current: {bfnthead.TABLE_SIZE}")
        _check_child_ofs("BFNTHEAD", bfnthead, (0,))
        # the engine rejects the file if the first 4 bytes are not 0
        if any(bfnthead.unknown_1):
            violations.append("All bytes of BFNTHEAD.unknown_1 must be 0")
    return violations


def validate_bfnthdet(bfnthdet: ABF_BFNTHDET) -> list[str]:
    violations: list[str] = []
    if bfnthdet.SIGNATURE != b"BFNTHDET":
        violations.append(f"BFNTHDET.SIGNATURE must be 'BFNTHDET', current: '{sig_to_str(bfnthdet.SIGNATURE)}'")
    else:
        if bfnthdet.TABLE_SIZE != HDET_SIZE:
            violations.append(f"Size of BFNTHDET table must be {HDET_SIZE}, current: {bfnthdet.TABLE_SIZE}")
        _check_child_ofs("BFNTHDET", bfnthdet, (0, bfnthdet.TABLE_SIZE + HEADER_SIZE))
        if bfnthdet.unknown_1 != 0x20:
            log.warning("Value of BFNTHDET.unknown_1 may be 0x20, current: 0x%X", bfnthdet.unknown_1)
        if bfnthdet.FONT_SIZE == 0:
            violations.append("BFNTHDET.FONT_SIZE must not be 0 (the engine divides by it)")  # scale = text size / FONT_SIZE
        violations += _validate_cstr("BFNTHDET.FONT_NAME", bfnthdet.FONT_NAME, allow_empty=True)
    return violations


def validate_bfnthcmn(bfnthcmn: ABF_BFNTHCMN, bfntcblk: ABF_BFNTCBLK) -> list[str]:
    violations: list[str] = []
    if bfnthcmn.SIGNATURE != b"BFNTHCMN":
        violations.append(f"BFNTHCMN.SIGNATURE must be 'BFNTHCMN', current: '{sig_to_str(bfnthcmn.SIGNATURE)}'")
    else:
        if bfnthcmn.TABLE_SIZE != HCMN_SIZE:
            violations.append(f"Size of BFNTHCMN table must be {HCMN_SIZE}, current: {bfnthcmn.TABLE_SIZE}")
        _check_child_ofs("BFNTHCMN", bfnthcmn, (0,))
        if bfnthcmn.GLYPH_COUNT != len(bfntcblk.GLYPH_LIST):
            violations.append(f"BFNTHCMN.GLYPH_COUNT must be {len(bfntcblk.GLYPH_LIST)}, current: {bfnthcmn.GLYPH_COUNT}")
        if bfnthcmn.ATLAS_COUNT != 1:
            violations.append(f"BFNTHCMN.ATLAS_COUNT must be 1 (only a single atlas is supported), current: {bfnthcmn.ATLAS_COUNT}")
        if bfnthcmn.ATLAS_WIDTH == 0:
            violations.append("BFNTHCMN.ATLAS_WIDTH must not be 0")
        if bfnthcmn.ATLAS_HEIGHT == 0:
            violations.append("BFNTHCMN.ATLAS_HEIGHT must not be 0")
    return violations


def validate_bfntpblk(bfntpblk: ABF_BFNTPBLK) -> list[str]:
    violations: list[str] = []
    if bfntpblk.SIGNATURE != b"BFNTPBLK":
        violations.append(f"BFNTPBLK.SIGNATURE must be 'BFNTPBLK', current: '{sig_to_str(bfntpblk.SIGNATURE)}'")
    else:
        # BFNTPBLK has BFNTPINF as the child table
        expected_table_size = HEADER_SIZE + PINF_SIZE
        if bfntpblk.TABLE_SIZE != expected_table_size:
            violations.append(f"Size of BFNTPBLK table must be {expected_table_size}, current: {bfntpblk.TABLE_SIZE}")
        # the engine starts reading the child table at this offset
        if bfntpblk.CHILD_OFS != HEADER_SIZE:
            violations.append(f"BFNTPBLK.CHILD_OFS must be {HEADER_SIZE}, current: {bfntpblk.CHILD_OFS}")
    return violations


def validate_bfntpinf(bfntpinf: ABF_BFNTPINF) -> list[str]:
    violations: list[str] = []
    if bfntpinf.SIGNATURE != b"BFNTPINF":
        violations.append(f"BFNTPINF.SIGNATURE must be 'BFNTPINF', current: '{sig_to_str(bfntpinf.SIGNATURE)}'")
    else:
        if bfntpinf.TABLE_SIZE != PINF_SIZE:
            violations.append(f"Size of BFNTPINF table must be {PINF_SIZE}, current: {bfntpinf.TABLE_SIZE}")
        _check_child_ofs("BFNTPINF", bfntpinf, (0,))
        violations += _validate_cstr("BFNTPINF.ATLAS_NAME", bfntpinf.ATLAS_NAME, allow_empty=False)
    return violations


def validate_bfntcblk(bfntcblk: ABF_BFNTCBLK, bfnthcmn: ABF_BFNTHCMN) -> list[str]:
    violations: list[str] = []
    if bfntcblk.SIGNATURE != b"BFNTCBLK":
        violations.append(f"BFNTCBLK.SIGNATURE must be 'BFNTCBLK', current: '{sig_to_str(bfntcblk.SIGNATURE)}'")
    else:
        glyph_list = bfntcblk.GLYPH_LIST
        expected_table_size = GLYPH_SIZE * len(glyph_list)
        if bfntcblk.TABLE_SIZE != expected_table_size:
            violations.append(f"Size of BFNTCBLK table must be a multiple of {GLYPH_SIZE}, current: {bfntcblk.TABLE_SIZE}")
        _check_child_ofs("BFNTCBLK", bfntcblk, (0, bfntcblk.TABLE_SIZE + HEADER_SIZE))

        seen: set[int] = set()
        sorted_ok = True
        prev = -1
        unknown_1_count = 0
        for i, glyph in enumerate(glyph_list):
            codepoint = glyph.CODEPOINT
            if codepoint != DEFAULT_GLYPH_CODEPOINT:
                if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                    violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].CODEPOINT must be a unicode scalar value or 0xFFFFFFFF, current: 0x{codepoint:08X}")
                if codepoint <= prev:
                    sorted_ok = False
                prev = codepoint
            if codepoint in seen:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].CODEPOINT is duplicated: 0x{codepoint:08X}")
            seen.add(codepoint)

            # the engine uses only the lower 1 byte of these values
            if glyph.W > 0xFF:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].W must be less than 256, current: {glyph.W}")
            if glyph.H > 0xFF:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].H must be less than 256, current: {glyph.H}")
            if not -128 <= glyph.OFFSET_X <= 127:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].OFFSET_X must be between -128 and 127, current: {glyph.OFFSET_X}")
            if not -128 <= glyph.OFFSET_Y <= 127:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].OFFSET_Y must be between -128 and 127, current: {glyph.OFFSET_Y}")
            if glyph.ADVANCE > 127:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].ADVANCE must be less than 128, current: {glyph.ADVANCE}")

            if glyph.X + glyph.W > bfnthcmn.ATLAS_WIDTH or glyph.Y + glyph.H > bfnthcmn.ATLAS_HEIGHT:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}] (x: {glyph.X}, y: {glyph.Y}, w: {glyph.W}, h: {glyph.H}) is out of the atlas ({bfnthcmn.ATLAS_WIDTH}x{bfnthcmn.ATLAS_HEIGHT})")
            if glyph.ATLAS_INDEX >= bfnthcmn.ATLAS_COUNT:
                violations.append(f"BFNTCBLK.GLYPH_LIST[{i}].ATLAS_INDEX must be less than {bfnthcmn.ATLAS_COUNT}, current: {glyph.ATLAS_INDEX}")
            if glyph.unknown_1 != 0x0F:
                unknown_1_count += 1
            if any(glyph.GLYPH_PAD):
                violations.append(f"All bytes of BFNTCBLK.GLYPH_LIST[{i}].GLYPH_PAD must be 0")

        if not sorted_ok:
            log.warning("BFNTCBLK.GLYPH_LIST may be sorted by CODEPOINT in ascending order")
        if unknown_1_count:
            log.warning("Value of BFNTCBLK.GLYPH_LIST[].unknown_1 may be 0x0F, but %d glyph(s) are not", unknown_1_count)
    return violations


def validate_geneeof(geneeof: ABF_GENEEOF) -> list[str]:
    violations: list[str] = []
    if geneeof.SIGNATURE != b"GENEEOF ":
        violations.append(f"GENEEOF.SIGNATURE must be 'GENEEOF ', current: '{sig_to_str(geneeof.SIGNATURE)}'")
    else:
        if geneeof.TABLE_SIZE != 0:
            violations.append(f"Size of GENEEOF table must be 0, current: {geneeof.TABLE_SIZE}")
        _check_child_ofs("GENEEOF", geneeof, (0,))
    return violations
