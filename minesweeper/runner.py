import json
import queue
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .browser import GameBrowser
from .model import Stopped, UNKNOWN
from .solver import solve


@dataclass(frozen=True)
class Options:
    mode: str = '初级'
    delay_ms: int = 25
    real_mouse: bool = False
    allow_guess: bool = True
    show_pointer: bool = True
    audit: bool = False


def play(game, options, stop, emit, audit=None):
    board = game.start_game(options.mode, options.real_mouse)
    emit('log', f'{options.mode}：{board.width} × {board.height}，{board.total_mines} 颗雷')
    clicks, guesses = 0, 0
    start = time.monotonic()
    while board.status == 'playing':
        if stop.is_set():
            raise Stopped()
        decision = solve(board, stop)
        if audit:
            data = asdict(decision)
            data['safe'] = sorted(decision.safe)
            data['mines'] = sorted(decision.mines)
            audit.write(json.dumps({'visible_board': asdict(board), 'decision': data}, ensure_ascii=False) + '\n')
            audit.flush()
        actions = [(c, True) for c in sorted(decision.mines)]
        actions += [(c, False) for c in sorted(decision.safe)]
        if decision.guess is not None:
            label = '模型概率' if decision.exact else '启发式估计'
            row, col = divmod(decision.guess, board.width)
            emit('log', f'需猜测：第 {row + 1} 行 {col + 1} 列，'
                        f'踩雷风险 {decision.risk:.1%}（{label}）')
            if not options.allow_guess:
                emit('log', '已按设置停止：没有找到可证明安全的一步。')
                return {'status': 'needs_guess', 'clicks': clicks, 'guesses': guesses,
                        'seconds': time.monotonic() - start}
            guesses += 1
            actions.append((decision.guess, False))
        else:
            emit('log', f'{decision.reason}：打开 {len(decision.safe)} 格，标记 {len(decision.mines)} 雷')
        if not actions:
            raise RuntimeError('仍有未完成格子，但求解器没有产生动作；已停止')
        for cell, flag in actions:
            if stop.is_set():
                raise Stopped()
            # A previous safe click may have expanded several queued cells.
            if board.cells[cell] != UNKNOWN:
                continue
            board = game.click_cell(cell, board, flag, options.show_pointer)
            clicks += 1
            emit('stats', {'clicks': clicks, 'guesses': guesses,
                           'seconds': time.monotonic() - start,
                           'opened': sum(v >= 0 for v in board.cells),
                           'safe_total': len(board.cells) - board.total_mines})
            if board.status != 'playing':
                break
            if stop.wait(options.delay_ms / 1000):
                raise Stopped()
    return {'status': board.status, 'clicks': clicks, 'guesses': guesses,
            'seconds': time.monotonic() - start}


class Worker(threading.Thread):
    """The browser is created, used, and destroyed in this thread only."""
    def __init__(self, events, stop):
        super().__init__(daemon=True, name='minesweeper-browser')
        self.commands = queue.Queue()
        self.events = events
        self.stop_event = stop

    def emit(self, kind, payload):
        self.events.put((kind, payload))

    def run(self):
        game = None
        try:
            while True:
                try:
                    command, options = self.commands.get(timeout=0.1)
                except queue.Empty:
                    # Pump Playwright's events while leaving the finished board open.
                    if game and game.page and not game.page.is_closed():
                        try:
                            game.page.wait_for_timeout(20)
                        except Exception:
                            pass
                    continue
                if command == 'quit':
                    break
                try:
                    if game is None or game.page.is_closed():
                        if game:
                            game.close()
                        self.emit('log', '正在打开专用浏览器……')
                        game = GameBrowser(self.stop_event)
                        game.open()
                    if options.real_mouse:
                        self.emit('log', '即将移动桌面光标，浏览器执行点击；Esc / F8 可全局停止。')
                    if options.audit:
                        folder = Path(__file__).resolve().parent.parent / 'logs'
                        folder.mkdir(exist_ok=True)
                        path = folder / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.jsonl')
                        self.emit('log', f'可见棋盘审计日志：{path}')
                        with path.open('w', encoding='utf-8') as audit:
                            result = play(game, options, self.stop_event, self.emit, audit)
                    else:
                        result = play(game, options, self.stop_event, self.emit)
                    self.emit('done', result)
                except Stopped:
                    self.emit('stopped', '已停止点击；浏览器保留当前棋盘。')
                except Exception as exc:
                    self.emit('error', str(exc))
                    # Recover cleanly next time, including partial browser initialization.
                    if game:
                        try:
                            game.close()
                        except Exception:
                            pass
                    game = None
        finally:
            if game:
                try:
                    game.close()
                except Exception:
                    pass
