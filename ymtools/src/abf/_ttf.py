import logging
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ymtools.src.abf._atlas import PADDING
from ymtools.src.abf._cmap import read_cmap
from ymtools.src.abf.exceptions import AbfBuildException

__all__ = ["TtfFont", "RenderedGlyph"]
log = logging.getLogger(__name__)


"""
글리프 렌더링 정리
- 글자 크기는 abf의 폰트 크기(FONT_SIZE)를 픽셀 단위로 쓴다
- 글자는 기준선(baseline)을 기준으로 그린다. 줄 위쪽에서 기준선까지의 거리(baseline)는 ttf의 ascent와 descent 비율을 줄 높이(LINE_BASE)에 맞춰 나눈 값이며
  baseline 옵션으로 직접 정할 수 있다
- 글리프의 OFFSET_X는 펜 위치에서 잉크 왼쪽까지, OFFSET_Y는 줄 위쪽에서 잉크 위쪽까지의 거리에서 여백을 뺀 값이다
- ADVANCE는 ttf의 글자 폭을 반올림한 값이다
"""


@dataclass(slots=True)
class RenderedGlyph:
    advance: int
    mask: Image.Image | None = None  # alpha of the ink with the padding. None if there is nothing to draw
    offset_x: int = 0
    offset_y: int = 0


class TtfFont:
    def __init__(self, path: Path, size: int, line_base: int, baseline: int | None = None) -> None:
        try:
            self.CODEPOINTS = read_cmap(path)
        except (OSError, ValueError) as e:
            raise AbfBuildException(f"Failed to read the font file: {path} ({e})")
        try:
            self.FONT = ImageFont.truetype(str(path), size=size, layout_engine=ImageFont.Layout.BASIC)  # BASIC for the hinted integer advance
        except OSError as e:
            raise AbfBuildException(f"Failed to open the font file: {path} ({e})")

        self.SIZE = size
        ascent, descent = self.FONT.getmetrics()
        if baseline is None:
            baseline = round(ascent * line_base / (ascent + descent)) if ascent + descent > 0 else ascent
        self.BASELINE = baseline
        log.info(f"Font: size {size}, ascent {ascent}, descent {descent}, baseline {self.BASELINE}, characters {len(self.CODEPOINTS)}")

    def has_glyph(self, codepoint: int) -> bool:
        return codepoint in self.CODEPOINTS

    def render(self, codepoint: int) -> RenderedGlyph:
        ch = chr(codepoint)
        advance = round(self.FONT.getlength(ch))

        # the origin is placed so the glyph has room on each side. if the ink reaches the edge of the canvas, it may be cut
        s = self.SIZE
        origin_x, origin_y = s, 3 * s
        canvas = Image.new("L", (4 * s, 4 * s), 0)
        ImageDraw.Draw(canvas).text((origin_x, origin_y), ch, fill=255, font=self.FONT, anchor="ls")

        bbox = canvas.getbbox()
        if bbox is None:
            return RenderedGlyph(advance=advance)
        x0, y0, x1, y1 = bbox
        if x0 == 0 or y0 == 0 or x1 == canvas.width or y1 == canvas.height:
            raise AbfBuildException(f"The glyph U+{codepoint:04X} is too large to render at the size {s}")

        mask = canvas.crop((x0 - PADDING, y0 - PADDING, x1 + PADDING, y1 + PADDING))
        return RenderedGlyph(
            advance=advance,
            mask=mask,
            offset_x=(x0 - origin_x) - PADDING,
            offset_y=self.BASELINE + (y0 - origin_y) - PADDING,
        )
