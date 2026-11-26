from dataclasses import dataclass

from PIL import Image

__all__ = ["Cell", "PADDING", "GAP", "BLANK_SIZE", "pack_cells", "draw_atlas"]


"""
아틀라스 배치 정리
- 글자는 잉크 영역(그려지는 픽셀의 최소 사각형)에 PADDING만큼의 투명한 여백을 더한 칸(Cell)에 담는다. 글리프의 W, H가 이 칸의 크기이다
- 칸 사이에는 GAP만큼의 빈 공간을 둔다. 여백과 합쳐서 확대/축소할 때 이웃한 글자가 번지지 않게 한다
- 칸은 높이가 큰 것부터 줄(shelf) 단위로 왼쪽에서 오른쪽으로 채운다. 아틀라스 상의 위치 순서는 abf에서 의미가 없다
- 아틀라스를 벗어나는 칸이 있으면 배치하지 않고 필요한 높이를 알려준다
"""

PADDING = 1
GAP = 2
BLANK_SIZE = 2  # the size of the cell of a glyph that has nothing to draw (e.g. space)


@dataclass(slots=True)
class Cell:
    w: int
    h: int
    mask: Image.Image | None = None  # alpha of the cell. None if the cell is blank
    x: int = 0
    y: int = 0


def pack_cells(cells: list[Cell], width: int, height: int) -> int:
    """Sets x, y of the cells and returns the height that is used. If it is larger than the height, the cells must not be used."""
    x = 0
    y = 0
    shelf_h = 0
    for cell in sorted(cells, key=lambda c: (-c.h, -c.w)):
        if cell.w > width:
            raise ValueError(f"A glyph (w: {cell.w}) is wider than the atlas ({width})")
        if x + cell.w > width:
            x = 0
            y += shelf_h + GAP
            shelf_h = 0
        cell.x = x
        cell.y = y
        x += cell.w + GAP
        shelf_h = max(shelf_h, cell.h)
    return y + shelf_h


def draw_atlas(cells: list[Cell], width: int, height: int) -> Image.Image:
    # white with alpha, so the color does not fringe when the atlas is scaled
    alpha = Image.new("L", (width, height), 0)
    for cell in cells:
        if cell.mask is not None:
            alpha.paste(cell.mask, (cell.x, cell.y))

    atlas = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    atlas.putalpha(alpha)
    return atlas
