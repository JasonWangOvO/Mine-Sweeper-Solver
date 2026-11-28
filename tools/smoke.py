"""Live-site smoke test; reads only the same visible observer as the GUI."""
import argparse
import json
import sys
from pathlib import Path
from threading import Event

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from minesweeper.browser import GameBrowser
from minesweeper.native import enable_dpi_awareness
from minesweeper.runner import Options, play


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--headed', action='store_true')
    parser.add_argument('--native', action='store_true')
    parser.add_argument('--mode', choices=['初级', '中级', '高级', '满屏', 'all'], default='all')
    parser.add_argument('--rounds', type=int, default=1)
    args = parser.parse_args()
    if args.native and not args.headed:
        parser.error('--native requires --headed')
    enable_dpi_awareness()
    stop = Event()
    # Real mouse testing has the same emergency key monitor as the UI.
    from minesweeper.native import emergency_pressed
    from threading import Thread
    def monitor():
        while not stop.wait(0.015):
            if emergency_pressed():
                stop.set()
    Thread(target=monitor, daemon=True).start()
    game = GameBrowser(stop, headless=not args.headed)
    try:
        game.open()
        modes = ['初级', '中级', '高级', '满屏'] if args.mode == 'all' else [args.mode]
        for mode in modes:
            for run in range(args.rounds):
                def report(kind, data):
                    if kind == 'log' and ('猜测' in data or '×' in data):
                        print(data, flush=True)
                result = play(game, Options(mode=mode, delay_ms=0, real_mouse=args.native), stop, report)
                print(json.dumps({'mode': mode, 'run': run + 1, **result}, ensure_ascii=False), flush=True)
        folder = Path(__file__).resolve().parents[1] / 'artifacts'
        folder.mkdir(exist_ok=True)
        game.page.screenshot(path=str(folder / 'last-game.png'), full_page=False)
    finally:
        stop.set()
        game.close()


if __name__ == '__main__':
    main()
