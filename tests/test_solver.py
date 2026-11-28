import itertools
import random
import threading
from collections import Counter

import pytest

from minesweeper.model import Board, BoardError, FLAG, UNKNOWN, Stopped
from minesweeper.solver import (
    SearchLimit, constraints_for, enumerate_component, exact_decision,
    solve, split_components,
)


def visible_board(width, height, mines, opened, flags=()):
    empty = Board(width, height, len(mines), (UNKNOWN,) * (width * height))
    cells = [UNKNOWN] * (width * height)
    for cell in opened:
        cells[cell] = len(set(empty.neighbors(cell)) & set(mines))
    for cell in flags:
        cells[cell] = FLAG
    return Board(width, height, len(mines), tuple(cells))


def legal_layouts(board):
    unknown = board.unknown
    layouts = []
    for candidate in itertools.combinations(sorted(unknown), board.remaining):
        mines = set(candidate)
        if all(len(group & mines) == count for group, count in constraints_for(board).items()):
            layouts.append(mines)
    return layouts


def test_first_click_is_safe_by_website_contract():
    result = solve(Board(9, 9, 10, (UNKNOWN,) * 81))
    assert result.safe == {0}
    assert result.guess is None


def test_mark_and_open_from_visible_numbers():
    assert solve(Board(3, 1, 1, (1, UNKNOWN, UNKNOWN))).mines == {1}
    assert solve(Board(3, 1, 1, (1, FLAG, UNKNOWN))).safe == {2}


def test_symmetric_guess_and_global_weighting():
    board = Board(3, 1, 1, (UNKNOWN, 1, UNKNOWN))
    result = solve(board)
    assert result.guess in (0, 2)
    assert result.exact and result.risk == 0.5
    assert not result.safe and not result.mines


def test_subset_difference():
    from minesweeper.solver import deduce
    result = deduce({frozenset({0, 1}): 1, frozenset({0, 1, 2}): 1}, {0, 1, 2, 3, 4}, 2)
    assert 2 in result.safe


def test_conflicting_flags_fail_closed():
    with pytest.raises(BoardError):
        solve(Board(3, 1, 1, (0, FLAG, UNKNOWN)))


def test_cancel_is_checked_before_computation():
    event = threading.Event()
    event.set()
    with pytest.raises(Stopped):
        solve(Board(3, 1, 1, (UNKNOWN, 1, UNKNOWN)), event)


def test_truncated_search_cannot_produce_probabilities():
    cells = set(range(20))
    with pytest.raises(SearchLimit):
        enumerate_component(cells, {frozenset(cells): 10}, node_limit=1)


def test_complete_enumeration_distribution():
    result = enumerate_component({0, 1, 2}, {frozenset({0, 1}): 1, frozenset({1, 2}): 1})
    assert result.ways == Counter({1: 1, 2: 1})
    assert result.hits[1] == Counter({1: 1})
    assert result.hits[0] == Counter({2: 1})


@pytest.mark.parametrize('seed', range(80))
def test_deductions_and_probabilities_against_brute_force(seed):
    rng = random.Random(seed)
    mines = set(rng.sample(range(12), rng.randint(1, 4)))
    clear = sorted(set(range(12)) - mines)
    opened = set(rng.sample(clear, rng.randint(1, len(clear) - 1)))
    flags = set(rng.sample(sorted(mines), rng.randint(0, len(mines))))
    board = visible_board(4, 3, mines, opened, flags)
    layouts = legal_layouts(board)
    assert layouts
    decision = solve(board)
    assert all(not (decision.safe & layout) for layout in layouts)
    assert all(decision.mines <= layout for layout in layouts)
    if decision.guess is not None:
        assert decision.exact
        expected = sum(decision.guess in layout for layout in layouts) / len(layouts)
        assert decision.risk == pytest.approx(expected)
        assert expected == min(sum(cell in layout for layout in layouts) / len(layouts)
                               for cell in board.unknown)
    # Independently exercise global component weighting even when basic deduction suffices.
    comps = [enumerate_component(cells, groups) for cells, groups in split_components(constraints_for(board))]
    exact = exact_decision(board, comps)
    assert all(not (exact.safe & layout) for layout in layouts)
    assert all(exact.mines <= layout for layout in layouts)
    if exact.guess is not None:
        assert exact.risk == pytest.approx(sum(exact.guess in l for l in layouts) / len(layouts))
