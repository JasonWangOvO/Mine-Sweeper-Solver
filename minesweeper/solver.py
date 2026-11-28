"""Constraint solving. The only input is the immutable visible Board.

Complete component counts are weighted by the global remaining-mine count.
Incomplete searches are discarded, never used as proofs or exact probabilities.
"""
import math
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from threading import Event

from .model import Board, BoardError, FLAG, Stopped


@dataclass
class Decision:
    safe: set[int] = field(default_factory=set)
    mines: set[int] = field(default_factory=set)
    guess: int | None = None
    risk: float | None = None
    exact: bool = False
    reason: str = ""


@dataclass
class Counts:
    cells: tuple[int, ...]
    ways: Counter
    hits: dict[int, Counter]


class SearchLimit(Exception):
    pass


def check_stop(stop):
    if stop and stop.is_set():
        raise Stopped()


def constraints_for(board):
    constraints = {}
    unknown = board.unknown
    if not 0 <= board.remaining <= len(unknown):
        raise BoardError("旗标或剩余雷数与棋盘不一致")
    for cell, number in enumerate(board.cells):
        if number < 0:
            continue
        near = board.neighbors(cell)
        group = frozenset(i for i in near if i in unknown)
        count = number - sum(board.cells[i] == FLAG for i in near)
        add_constraint(constraints, group, count)
    return constraints


def add_constraint(constraints, group, count):
    if count < 0 or count > len(group):
        raise BoardError("可见数字与旗标矛盾；请重新开始")
    if not group:
        return False
    if group in constraints:
        if constraints[group] != count:
            raise BoardError("可见约束互相矛盾")
        return False
    constraints[group] = count
    return True


def deduce(constraints, unknown, remaining, stop=None):
    work = dict(constraints)
    add_constraint(work, frozenset(unknown), remaining)
    deadline = time.monotonic() + 0.18
    while True:
        check_stop(stop)
        safe, mines = set(), set()
        for group, count in work.items():
            if count == 0:
                safe.update(group)
            elif count == len(group):
                mines.update(group)
        if safe & mines:
            raise BoardError("推理结果矛盾")
        if safe or mines:
            return Decision(safe, mines, exact=True, reason="数字约束 / 集合差推理")
        # Compare only overlapping constraints, plus the global count.
        index = defaultdict(set)
        items = list(work.items())
        for j, (group, _) in enumerate(items):
            for cell in group:
                index[cell].add(j)
        changed = False
        for j, (small, count) in enumerate(items):
            check_stop(stop)
            if time.monotonic() > deadline or len(work) > 2000:
                return None
            candidates = index[next(iter(small))]
            for k in candidates:
                large, other = items[k]
                if len(small) < len(large) and small < large:
                    changed |= add_constraint(work, large - small, other - count)
        if not changed:
            return None


def split_components(constraints):
    by_cell = defaultdict(list)
    for group, count in constraints.items():
        for cell in group:
            by_cell[cell].append((group, count))
    unseen = set(by_cell)
    result = []
    while unseen:
        todo = [unseen.pop()]
        cells, groups = set(todo), {}
        while todo:
            for group, count in by_cell[todo.pop()]:
                groups[group] = count
                new = group & unseen
                unseen.difference_update(new)
                cells.update(new)
                todo.extend(new)
        result.append((cells, groups))
    return result


def enumerate_component(cells, constraints, stop=None, deadline=None, node_limit=160_000):
    if len(cells) > 90:
        raise SearchLimit()
    deadline = deadline or time.monotonic() + 0.45
    groups = list(constraints.items())
    # Follow the constraint frontier so equations become fully assigned early.
    # Merely sorting by degree scatters variables across a large border.
    pending = set(cells)
    ordered = []
    assigned = set()
    while pending:
        cell = max(pending, key=lambda c: (
            max((len(g & assigned) / len(g) for g, _ in groups if c in g), default=0),
            sum(c in g for g, _ in groups), -c))
        pending.remove(cell)
        assigned.add(cell)
        ordered.append(cell)
    order = tuple(ordered)
    membership = [[j for j, (g, _) in enumerate(groups) if c in g] for c in order]
    left = [len(g) for g, _ in groups]
    need = [n for _, n in groups]
    chosen = []
    ways = Counter()
    hits = {c: Counter() for c in order}
    nodes = 0

    def visit(pos, mines):
        nonlocal nodes
        nodes += 1
        if nodes % 256 == 0:
            check_stop(stop)
            if nodes > node_limit or time.monotonic() > deadline:
                raise SearchLimit()
        if pos == len(order):
            ways[mines] += 1
            for c in chosen:
                hits[c][mines] += 1
            return
        related = membership[pos]
        for value in (0, 1):
            for j in related:
                left[j] -= 1
                need[j] -= value
            if all(0 <= need[j] <= left[j] for j in related):
                if value:
                    chosen.append(order[pos])
                visit(pos + 1, mines + value)
                if value:
                    chosen.pop()
            for j in related:
                left[j] += 1
                need[j] += value

    check_stop(stop)
    visit(0, 0)
    if not ways:
        raise BoardError("没有满足可见数字的雷分布")
    return Counts(order, ways, hits)


def convolve(a, b, limit):
    result = Counter()
    for x, nx in a.items():
        for y, ny in b.items():
            if x + y <= limit:
                result[x + y] += nx * ny
    return result


def choose_guess(board, probabilities):
    # With equal risk prefer a corner / cells next to the known frontier.
    corners = {0, board.width - 1, len(board.cells) - board.width, len(board.cells) - 1}
    return min(probabilities, key=lambda c: (
        probabilities[c], c not in corners,
        -sum(board.cells[n] >= 0 for n in board.neighbors(c)), c))


def exact_decision(board, components, stop=None):
    frontier = set().union(*(set(c.cells) for c in components))
    free = board.unknown - frontier
    remaining = board.remaining
    prefix = [Counter({0: 1})]
    for comp in components:
        check_stop(stop)
        prefix.append(convolve(prefix[-1], comp.ways, remaining))
    suffix = [Counter() for _ in range(len(components) + 1)]
    suffix[-1] = Counter({0: 1})
    for j in range(len(components) - 1, -1, -1):
        suffix[j] = convolve(components[j].ways, suffix[j + 1], remaining)

    def combinations(n, k):
        return math.comb(n, k) if 0 <= k <= n else 0

    total = sum(count * combinations(len(free), remaining - k)
                for k, count in prefix[-1].items())
    if not total:
        raise BoardError("总雷数与可见约束不一致")
    numerators = {}
    for j, comp in enumerate(components):
        check_stop(stop)
        others = convolve(prefix[j], suffix[j + 1], remaining)
        weight = {k: sum(n * combinations(len(free), remaining - k - m)
                         for m, n in others.items()) for k in comp.ways}
        for cell in comp.cells:
            numerators[cell] = sum(n * weight[k] for k, n in comp.hits[cell].items())
    if free:
        numerator = sum(n * combinations(len(free) - 1, remaining - k - 1)
                        for k, n in prefix[-1].items())
        numerators.update({cell: numerator for cell in free})
    # Use integers, not rounded floating-point 0 or 1, to prove moves.
    safe = {c for c, n in numerators.items() if n == 0}
    mines = {c for c, n in numerators.items() if n == total}
    if safe or mines:
        return Decision(safe, mines, exact=True, reason="完整枚举 + 全局剩余雷数")
    probabilities = {c: n / total for c, n in numerators.items()}
    guess = choose_guess(board, probabilities)
    return Decision(guess=guess, risk=probabilities[guess], exact=True,
                    reason="所有合法分布加权后的最低风险猜测")


def solve(board: Board, stop: Event | None = None) -> Decision:
    check_stop(stop)
    if board.status != "playing" or not board.unknown:
        return Decision(reason="游戏已结束")
    unknown = board.unknown
    if len(unknown) == len(board.cells):
        return Decision(safe={0}, exact=True, reason="首击：网站保证安全")
    constraints = constraints_for(board)
    decision = deduce(constraints, unknown, board.remaining, stop)
    if decision:
        return decision
    components, incomplete = [], False
    deadline = time.monotonic() + 0.8
    for cells, groups in split_components(constraints):
        check_stop(stop)
        try:
            if time.monotonic() > deadline:
                raise SearchLimit()
            components.append(enumerate_component(cells, groups, stop, deadline))
        except SearchLimit:
            incomplete = True
    if not incomplete:
        return exact_decision(board, components, stop)
    # A complete local component can still prove a move independently.
    safe, mines = set(), set()
    for comp in components:
        count = sum(comp.ways.values())
        safe.update(c for c in comp.cells if sum(comp.hits[c].values()) == 0)
        mines.update(c for c in comp.cells if sum(comp.hits[c].values()) == count)
    if safe or mines:
        return Decision(safe, mines, exact=True, reason="完整局部枚举")
    baseline = board.remaining / len(unknown)
    estimates = {c: baseline for c in unknown}
    local = defaultdict(list)
    for group, count in constraints.items():
        for cell in group:
            local[cell].append(count / len(group))
    for cell, values in local.items():
        estimates[cell] = max(values)
    for comp in components:
        total = sum(comp.ways.values())
        for cell in comp.cells:
            estimates[cell] = sum(comp.hits[cell].values()) / total
    guess = choose_guess(board, estimates)
    return Decision(guess=guess, risk=estimates[guess], exact=False,
                    reason="复杂边界达到计算上限，使用启发式风险估计")
