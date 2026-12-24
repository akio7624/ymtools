import logging
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ymtools.src.abf._atlas import BLANK_SIZE, Cell, draw_atlas, pack_cells
from ymtools.src.abf._json import dump_model, read_model
from ymtools.src.abf._model import DEFAULT_GLYPH_CODEPOINT, AbfModel, GlyphInfo
from ymtools.src.abf._tables import (
    ABF_BFNTCBLK, ABF_BFNTHCMN, ABF_BFNTHDET, ABF_BFNTHEAD, ABF_BFNTPBLK, ABF_BFNTPINF, ABF_ENDIBIGE, ABF_GENEEOF, ABF_GLYPH, GLYPH_SIZE,
    HEADER_SIZE,
)
from ymtools.src.abf._ttf import TtfFont
from ymtools.src.abf._txt import parse_text
from ymtools.src.abf._writer import (
    make_bfntcblk, make_bfnthcmn, make_bfnthdet, make_bfnthead, make_bfntpblk, make_bfntpinf, make_endibige, make_geneeof,
)
from ymtools.src.abf.abf import ABF
from ymtools.src.abf.exceptions import AbfBuildException

log = logging.getLogger(__name__)


"""
abf 빌드 과정 정리
1. txt를 읽어 글리프로 만들 글자와 대체 문자를 모은다. 대체 문자가 글자 목록에 없으면 자동으로 포함한다
2. json을 읽는다. 기존 글리프는 버리지만 글리프 값을 정할 때 참고한다
3. ttf를 읽고 각 글자를 렌더링한다
    - ttf는 여러 개를 줄 수 있다. 글자마다 앞에서부터 찾아 글리프가 있는 첫 ttf로 그린다. 기준선은 모두 첫 ttf의 것을 쓴다
    - 모든 ttf에 글리프가 없는 글자는 경고하고 제외한다. 제어문자는 그리지 않는 글리프로 만들며 경고하지 않는다
    - W, H, OFFSET_X, OFFSET_Y, ADVANCE는 ttf에서 구한다. 그릴 것이 없는 글자(공백 등)와 제어문자는 W, H를 BLANK_SIZE로 하고 그리지 않는다
    - 제어문자의 OFFSET_X, OFFSET_Y, ADVANCE는 기존 json의 같은 글자의 값을, 없으면 기존 글리프들에서 가장 많이 나온 값을 쓴다
    - ATLAS_INDEX, unknown_1은 기존 글리프들에서 가장 많이 나온 값을 쓴다
4. 대체 문자(기본 글리프)를 정한다
    - txt에 대체 문자가 있으면 그 글자의 영역과 값을 그대로 복사한다
    - 없으면 기존 json의 기본 글리프(코드포인트 0xFFFFFFFF)의 W, H, OFFSET, ADVANCE를 쓰는 그려지지 않는 영역으로 만든다. 기존 json에 기본 글리프가 없으면 만들지 않는다
5. 글리프의 칸을 아틀라스에 배치하고(아틀라스 크기는 json의 atlas) 아틀라스 이미지를 그린다. 아틀라스를 벗어나는 글리프가 있으면 예외
6. 글리프를 코드포인트 순으로 정렬해(기본 글리프가 맨 앞) json의 glyphs를 갱신한다
7. --compile-only이면 json과 아틀라스 png만 임시 파일에 쓰고 8로 간다. 아니면 abf도 임시 파일에 쓰고 abf를 다시 읽어 검증한다
8. 임시파일을 출력 파일로 이름 바꾼다(중간에 실패하면 지워져야함)
9. 끝

출력 경로
- json은 입력 json 파일을 덮어쓴다
- 아틀라스 png는 json 파일과 같은 폴더에 만든다. 파일 이름은 json의 atlas.name에서 첫 `.` 앞부분에 `.png`를 붙인 것이다
- abf는 출력 경로 파일이다
"""

MAX_NAME_SIZE = 31  # the name is 32 bytes, keep a room for the null terminator
MAX_LOG_CHARS = 30  # the number of the characters that are written into a log message


@dataclass(slots=True)
class _Entry:
    codepoint: int
    advance: int
    offset_x: int
    offset_y: int
    cell: Cell


def _mode(values: list[int], default: int) -> int:
    return Counter(values).most_common(1)[0][0] if values else default


def _is_control(codepoint: int) -> bool:
    return codepoint < 0x20 or 0x7F <= codepoint <= 0x9F


def _format_chars(codepoints: list[int]) -> str:
    shown = ", ".join(f"U+{c:04X}" + (f"({chr(c)})" if chr(c).isprintable() else "") for c in codepoints[:MAX_LOG_CHARS])
    return shown + (f", ... (+{len(codepoints) - MAX_LOG_CHARS})" if len(codepoints) > MAX_LOG_CHARS else "")


def make_abf_bytes(model: AbfModel) -> bytes:
    """Makes the abf file from the model. The glyphs are written in the order of the model."""
    font = model.font
    atlas = model.atlas

    font_name = font.name.encode("utf-8")
    atlas_name = atlas.name.encode("utf-8")
    if len(font_name) > MAX_NAME_SIZE:
        raise AbfBuildException(f"The font name must be at most {MAX_NAME_SIZE} bytes in utf-8: {font.name}")
    if len(atlas_name) > MAX_NAME_SIZE:
        raise AbfBuildException(f"The atlas name must be at most {MAX_NAME_SIZE} bytes in utf-8: {atlas.name}")

    glyph_list = [ABF_GLYPH(
        CODEPOINT=g.codepoint,
        X=g.x,
        Y=g.y,
        W=g.w,
        H=g.h,
        OFFSET_X=g.offset_x,
        OFFSET_Y=g.offset_y,
        ADVANCE=g.advance,
        ATLAS_INDEX=g.atlas_index,
        unknown_1=g.unknown_1,
        GLYPH_PAD=bytes(12),
    ) for g in model.glyphs]

    hdet_size = 64
    pinf_size = 32
    cblk_size = GLYPH_SIZE * len(glyph_list)

    # CHILD_OFS of BFNTHDET and BFNTCBLK is the end of the table like the original, the engine does not read it
    return b"".join([
        make_endibige(ABF_ENDIBIGE(SIGNATURE=b"ENDIBIGE", TABLE_SIZE=0, CHILD_OFS=0)),
        make_bfnthead(ABF_BFNTHEAD(SIGNATURE=b"BFNTHEAD", TABLE_SIZE=16, CHILD_OFS=0, unknown_1=bytes(16))),
        make_bfnthdet(ABF_BFNTHDET(
            SIGNATURE=b"BFNTHDET",
            TABLE_SIZE=hdet_size,
            CHILD_OFS=hdet_size + HEADER_SIZE,
            unknown_1=font.unknown_1,
            FONT_SIZE=font.size,
            unknown_2=font.unknown_2,
            unknown_3=font.unknown_3,
            LINE_BASE=font.line_base,
            unknown_4=font.unknown_4,
            FONT_NAME=font_name.ljust(32, b"\x00"),
        )),
        make_bfnthcmn(ABF_BFNTHCMN(
            SIGNATURE=b"BFNTHCMN",
            TABLE_SIZE=32,
            CHILD_OFS=0,
            GLYPH_COUNT=len(glyph_list),
            ATLAS_COUNT=atlas.count,
            ATLAS_WIDTH=atlas.width,
            ATLAS_HEIGHT=atlas.height,
            unknown_1=atlas.unknown_1,
        )),
        make_bfntpblk(ABF_BFNTPBLK(SIGNATURE=b"BFNTPBLK", TABLE_SIZE=HEADER_SIZE + pinf_size, CHILD_OFS=HEADER_SIZE)),
        make_bfntpinf(ABF_BFNTPINF(SIGNATURE=b"BFNTPINF", TABLE_SIZE=pinf_size, CHILD_OFS=0, ATLAS_NAME=atlas_name.ljust(32, b"\x00"))),
        make_bfntcblk(ABF_BFNTCBLK(SIGNATURE=b"BFNTCBLK", TABLE_SIZE=cblk_size, CHILD_OFS=cblk_size + HEADER_SIZE, GLYPH_LIST=glyph_list)),
        make_geneeof(ABF_GENEEOF(SIGNATURE=b"GENEEOF ", TABLE_SIZE=0, CHILD_OFS=0)),
    ])


class AbfBuilder:
    def __init__(self, txt_path: Path, json_path: Path, ttf_paths: list[Path], output_path: Path | None, compile_only: bool = False, baseline: int | None = None) -> None:
        if not compile_only:
            if output_path is None:
                raise AbfBuildException("The output path is required unless --compile-only is given")
            if not output_path.name.lower().endswith(".abf"):
                raise AbfBuildException(f"The output file must be an abf file: {output_path}")
        elif output_path is not None:
            log.warning("The output path is ignored because --compile-only is given: %s", output_path)

        for path in (txt_path, json_path, *ttf_paths):
            if not path.is_file():
                raise AbfBuildException(f"File not found: {path}")

        self.TXT_PATH = txt_path
        self.JSON_PATH = json_path
        self.TTF_PATHS = ttf_paths
        self.OUTPUT_PATH = None if compile_only else output_path
        self.COMPILE_ONLY = compile_only
        self.BASELINE = baseline

    def run(self) -> int:
        log.info("AbfBuilder starting")

        # load txt
        log.info("Load txt")
        try:
            replacement, chars = parse_text(self.TXT_PATH.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            raise AbfBuildException(f"Failed to read the txt file: {self.TXT_PATH} ({type(e).__name__}: {e})")
        codepoints = self._collect_codepoints(replacement, chars)

        # load json
        log.info("Load json")
        model = read_model(self.JSON_PATH)
        atlas_stem = model.atlas.name.split(".")[0]
        if not atlas_stem:
            raise AbfBuildException("atlas.name of the json must not be empty")
        png_path = self.JSON_PATH.with_name(atlas_stem + ".png")

        # compile
        primary = TtfFont(self.TTF_PATHS[0], model.font.size, model.font.line_base, self.BASELINE)
        # the fallbacks use the baseline of the primary font, so their glyphs are on the same line
        ttfs = [primary] + [TtfFont(path, model.font.size, model.font.line_base, primary.BASELINE) for path in self.TTF_PATHS[1:]]
        glyphs, cells = self._make_glyphs(model, ttfs, codepoints, replacement)
        new_model = AbfModel(font=model.font, atlas=model.atlas, glyphs=glyphs)

        log.info("Draw atlas")
        atlas_image = draw_atlas(cells, model.atlas.width, model.atlas.height)

        # write the files to the temp paths, and rename them if all of them are made
        paths: dict[str, Path] = {"json": self.JSON_PATH, "png": png_path}
        if self.OUTPUT_PATH is not None:
            paths["abf"] = self.OUTPUT_PATH
        temp_paths = {kind: path.with_name(path.name + ".tmp") for kind, path in paths.items()}
        try:
            for path in paths.values():
                path.parent.mkdir(parents=True, exist_ok=True)

            log.info(f"Make json: {paths['json']}")
            temp_paths["json"].write_text(dump_model(new_model), encoding="utf-8", newline="\n")
            log.info(f"Make atlas: {paths['png']}")
            atlas_image.save(temp_paths["png"], format="PNG")
            if "abf" in paths:
                log.info(f"Make abf: {paths['abf']}")
                temp_paths["abf"].write_bytes(make_abf_bytes(new_model))
                ABF.read_abf(temp_paths["abf"])  # validate the made abf

            for kind, path in paths.items():
                temp_paths[kind].replace(path)
        except BaseException:
            for temp_path in temp_paths.values():
                temp_path.unlink(missing_ok=True)
            raise

        log.info("AbfBuilder finished")
        return 0

    def _collect_codepoints(self, replacement: str, chars: str) -> list[int]:
        codepoints = list(dict.fromkeys(ord(c) for c in chars))
        if len(codepoints) != len(chars):
            log.warning("%d duplicated character(s) in the txt are ignored", len(chars) - len(codepoints))
        if replacement and ord(replacement) not in codepoints:
            log.info(f"The replacement character is not in the character list, so it is added: U+{ord(replacement):04X}")
            codepoints.append(ord(replacement))

        surrogates = [c for c in codepoints if 0xD800 <= c <= 0xDFFF]
        if surrogates:
            raise AbfBuildException(f"The txt has surrogate code point(s) that are not characters: {_format_chars(surrogates)}")
        log.info(f"Characters: {len(codepoints)}")
        return codepoints

    def _make_glyphs(self, model: AbfModel, ttfs: list[TtfFont], codepoints: list[int], replacement: str) -> tuple[list[GlyphInfo], list[Cell]]:
        old_glyphs = {g.codepoint: g for g in model.glyphs}
        old_plain = [g for g in model.glyphs if g.codepoint != DEFAULT_GLYPH_CODEPOINT]

        # the values that cannot be got from the ttf are the most common values of the old glyphs
        atlas_index = _mode([g.atlas_index for g in old_plain], 0)
        unknown_1 = _mode([g.unknown_1 for g in old_plain], 0x0F)
        common_offset_x = _mode([g.offset_x for g in old_plain], 0)
        common_offset_y = _mode([g.offset_y for g in old_plain], 0)
        common_advance = _mode([g.advance for g in old_plain], model.font.size)

        # the glyphs that have nothing to draw share the cell
        blank_cells: dict[tuple[int, int], Cell] = {}

        def get_blank_cell(w: int, h: int) -> Cell:
            return blank_cells.setdefault((w, h), Cell(w=w, h=h))

        log.info("Render glyphs")
        entries: dict[int, _Entry] = {}
        missing: list[int] = []
        cells: list[Cell] = []
        fallback: list[int] = []
        for codepoint in codepoints:
            if _is_control(codepoint):
                old = old_glyphs.get(codepoint)
                entries[codepoint] = _Entry(
                    codepoint=codepoint,
                    advance=old.advance if old else common_advance,
                    offset_x=old.offset_x if old else common_offset_x,
                    offset_y=old.offset_y if old else common_offset_y,
                    cell=get_blank_cell(BLANK_SIZE, BLANK_SIZE),
                )
            elif (ttf := next((t for t in ttfs if t.has_glyph(codepoint)), None)) is None:
                missing.append(codepoint)
            else:
                if ttf is not ttfs[0]:
                    fallback.append(codepoint)
                rendered = ttf.render(codepoint)
                if rendered.mask is None:
                    cell = get_blank_cell(BLANK_SIZE, BLANK_SIZE)
                else:
                    cell = Cell(w=rendered.mask.width, h=rendered.mask.height, mask=rendered.mask)
                    cells.append(cell)
                entries[codepoint] = _Entry(
                    codepoint=codepoint,
                    advance=rendered.advance,
                    offset_x=rendered.offset_x,
                    offset_y=rendered.offset_y,
                    cell=cell,
                )
        if fallback:
            log.info("%d character(s) are drawn with the fallback ttf: %s", len(fallback), _format_chars(fallback))
        if missing:
            log.warning("%d character(s) are not in the ttf and are not added to the font: %s", len(missing), _format_chars(missing))
        if not entries:
            raise AbfBuildException("There is no glyph to make")

        # the default glyph
        default: _Entry | None = None
        if replacement:
            default = entries.get(ord(replacement))
            if default is None:
                log.warning("The replacement character is not in the ttf, so it is ignored: U+%04X", ord(replacement))
            else:
                default = _Entry(codepoint=DEFAULT_GLYPH_CODEPOINT, advance=default.advance, offset_x=default.offset_x, offset_y=default.offset_y, cell=default.cell)
        if default is None:
            old_default = old_glyphs.get(DEFAULT_GLYPH_CODEPOINT)
            if old_default is not None:
                default = _Entry(
                    codepoint=DEFAULT_GLYPH_CODEPOINT,
                    advance=old_default.advance,
                    offset_x=old_default.offset_x,
                    offset_y=old_default.offset_y,
                    cell=get_blank_cell(max(old_default.w, 1), max(old_default.h, 1)),
                )
            else:
                log.info("The default glyph is not made, the engine uses the top left of the atlas as the replacement glyph")

        # put the cells into the atlas
        cells += list(blank_cells.values())
        used_height = pack_cells(cells, model.atlas.width, model.atlas.height)
        if used_height > model.atlas.height:
            raise AbfBuildException(f"The atlas ({model.atlas.width}x{model.atlas.height}) is too small for the glyphs, atlas.height of the json must be at least {used_height}")
        log.info(f"Atlas usage: {used_height}/{model.atlas.height} (height)")

        # the default glyph comes first, the others are sorted by the code point
        ordered = ([default] if default is not None else []) + [entries[c] for c in sorted(entries)]
        glyphs = [GlyphInfo(
            codepoint=e.codepoint,
            x=e.cell.x,
            y=e.cell.y,
            w=e.cell.w,
            h=e.cell.h,
            offset_x=e.offset_x,
            offset_y=e.offset_y,
            advance=e.advance,
            atlas_index=atlas_index,
            unknown_1=unknown_1,
        ) for e in ordered]
        self._check_range(glyphs)
        return glyphs, cells

    def _check_range(self, glyphs: list[GlyphInfo]) -> None:
        # the engine uses only the lower 1 byte of these values
        violations: list[str] = []
        for g in glyphs:
            if g.w > 0xFF or g.h > 0xFF:
                violations.append(f"U+{g.codepoint:04X}: the size of the glyph must be less than 256 (w: {g.w}, h: {g.h})")
            if not -128 <= g.offset_x <= 127 or not -128 <= g.offset_y <= 127:
                violations.append(f"U+{g.codepoint:04X}: the offset of the glyph must be between -128 and 127 (offset_x: {g.offset_x}, offset_y: {g.offset_y})")
            if not 0 <= g.advance <= 127:
                violations.append(f"U+{g.codepoint:04X}: the advance of the glyph must be between 0 and 127 (advance: {g.advance})")
        if violations:
            for v in violations[:MAX_LOG_CHARS]:
                log.error(v)
            raise AbfBuildException(f"{len(violations)} glyph value(s) are out of the range that abf can store. Check the font size of the json")
