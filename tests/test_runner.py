from threading import Event

from minesweeper.model import Board, FLAG, UNKNOWN
from minesweeper.runner import Options, play


class FakeGame:
    def __init__(self, board):
        self.board = board
        self.clicks = []

    def start_game(self, *args):
        return self.board

    def click_cell(self, *args):
        self.clicks.append(args)
        raise AssertionError('Should have stopped before guessing')


def test_guess_disabled_never_clicks():
    game = FakeGame(Board(3, 1, 1, (UNKNOWN, 1, UNKNOWN)))
    result = play(game, Options(allow_guess=False), Event(), lambda *args: None)
    assert result['status'] == 'needs_guess'
    assert result['guesses'] == 0 and game.clicks == []


def test_expanded_cells_are_not_clicked_again():
    class ExpandGame(FakeGame):
        def click_cell(self, cell, board, flag, pointer):
            self.clicks.append(cell)
            if flag:
                self.board = Board(4, 1, 1, (1, FLAG, UNKNOWN, UNKNOWN))
            else:
                self.board = Board(4, 1, 1, (1, FLAG, 1, 0), 'won')
            return self.board
    game = ExpandGame(Board(4, 1, 1, (1, UNKNOWN, UNKNOWN, UNKNOWN)))
    result = play(game, Options(delay_ms=0), Event(), lambda *args: None)
    assert result['status'] == 'won'
    assert game.clicks == [1, 2]
