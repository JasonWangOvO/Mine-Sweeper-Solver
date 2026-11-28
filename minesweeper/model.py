from dataclasses import dataclass

UNKNOWN = -1
FLAG = -2
MINE = -3  # Only a mine already displayed after the game ends.


class Stopped(Exception):
    pass


class BoardError(ValueError):
    pass


@dataclass(frozen=True)
class Board:
    width: int
    height: int
    total_mines: int
    cells: tuple[int, ...]
    status: str = "playing"

    def __post_init__(self):
        if self.width < 1 or self.height < 1 or len(self.cells) != self.width * self.height:
            raise BoardError("棋盘尺寸不完整")
        if not 0 <= self.total_mines < len(self.cells):
            raise BoardError("雷数不合法")
        if any(v not in range(-3, 9) for v in self.cells):
            raise BoardError("存在无法识别的格子；已停止以免误点")

    def neighbors(self, cell):
        row, col = divmod(cell, self.width)
        return tuple(y * self.width + x
                     for y in range(max(0, row - 1), min(self.height, row + 2))
                     for x in range(max(0, col - 1), min(self.width, col + 2))
                     if (y, x) != (row, col))

    @property
    def unknown(self):
        return {i for i, v in enumerate(self.cells) if v == UNKNOWN}

    @property
    def remaining(self):
        return self.total_mines - self.cells.count(FLAG)
