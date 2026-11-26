import struct
from pathlib import Path

__all__ = ["read_cmap"]


"""
ttf/otf/ttc 파일의 cmap 테이블에서 글리프가 있는 코드포인트의 집합을 읽는다
유니코드 서브테이블(플랫폼 0, 플랫폼 3의 인코딩 1과 10) 중 포맷 4와 12만 지원하며, 글리프 번호가 0(.notdef)인 코드포인트는 없는 것으로 본다
ttc는 첫 번째 폰트를 읽는다(Pillow가 기본으로 여는 폰트와 같다)
"""


def read_cmap(path: Path) -> set[int]:
    data = path.read_bytes()
    try:
        return _read_cmap(data)
    except struct.error as e:
        raise ValueError(f"The font file is broken ({e})")


def _read_cmap(data: bytes) -> set[int]:
    font_ofs = 0
    if data[:4] == b"ttcf":
        font_ofs = struct.unpack_from(">I", data, 12)[0]
    elif data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        raise ValueError("The font file must be a ttf, otf or ttc file")

    table_count = struct.unpack_from(">H", data, font_ofs + 4)[0]
    cmap_ofs = -1
    for i in range(table_count):
        tag, _checksum, ofs, _length = struct.unpack_from(">4sIII", data, font_ofs + 12 + (16 * i))
        if tag == b"cmap":
            cmap_ofs = ofs
            break
    if cmap_ofs < 0:
        raise ValueError("The font file has no cmap table")

    codepoints: set[int] = set()
    subtable_count = struct.unpack_from(">H", data, cmap_ofs + 2)[0]
    for i in range(subtable_count):
        platform, encoding, sub_ofs = struct.unpack_from(">HHI", data, cmap_ofs + 4 + (8 * i))
        if not (platform == 0 or (platform == 3 and encoding in (1, 10))):
            continue

        base = cmap_ofs + sub_ofs
        fmt = struct.unpack_from(">H", data, base)[0]
        if fmt == 4:
            _read_format4(data, base, codepoints)
        elif fmt == 12:
            _read_format12(data, base, codepoints)
    return codepoints


def _read_format4(data: bytes, base: int, codepoints: set[int]) -> None:
    seg_count = struct.unpack_from(">H", data, base + 6)[0] // 2
    end_ofs = base + 14
    start_ofs = end_ofs + (2 * seg_count) + 2  # +2 for reservedPad
    delta_ofs = start_ofs + (2 * seg_count)
    range_ofs = delta_ofs + (2 * seg_count)

    for i in range(seg_count):
        end = struct.unpack_from(">H", data, end_ofs + (2 * i))[0]
        start = struct.unpack_from(">H", data, start_ofs + (2 * i))[0]
        delta = struct.unpack_from(">h", data, delta_ofs + (2 * i))[0]
        range_offset = struct.unpack_from(">H", data, range_ofs + (2 * i))[0]
        for c in range(start, end + 1):
            if c == 0xFFFF:
                continue
            if range_offset == 0:
                gid = (c + delta) & 0xFFFF
            else:
                # the offset is relative to the idRangeOffset entry of the segment
                gid = struct.unpack_from(">H", data, range_ofs + (2 * i) + range_offset + (2 * (c - start)))[0]
                if gid != 0:
                    gid = (gid + delta) & 0xFFFF
            if gid != 0:
                codepoints.add(c)


def _read_format12(data: bytes, base: int, codepoints: set[int]) -> None:
    group_count = struct.unpack_from(">I", data, base + 12)[0]
    for i in range(group_count):
        start, end, start_gid = struct.unpack_from(">III", data, base + 16 + (12 * i))
        for c in range(start, end + 1):
            if start_gid + (c - start) != 0:
                codepoints.add(c)
