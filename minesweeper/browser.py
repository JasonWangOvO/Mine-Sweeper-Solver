import json
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, Error as PlaywrightError

from .model import Board, BoardError, FLAG, UNKNOWN, Stopped
from .native import NativeMouse

ASSETS = Path(__file__).parent
URL = 'https://www.minesweeper.cn/'
MODES = {'初级': 1, '中级': 2, '高级': 3, '满屏': 4}

# The site's full-screen mode uses body.clientWidth / body.clientHeight, even
# though its instructions make the body taller than the viewport. Keep its
# canvas and counter row, but give the body a viewport-based layout before
# selecting the mode. In quirks mode body.clientHeight means viewport height;
# after selection, hide the difficulty strip so the board's top stays within
# the 54 px allowance used by the site. Never scale its 25 px input grid.
BOARD_VIEW_CSS = '''
html { height: 100%; overflow: hidden !important; }
body {
    width: 100vw !important;
    height: calc(100vh - 40px) !important;
    min-height: 0 !important;
    margin: 0 !important;
    overflow: hidden !important;
}
body > :not(.ms-assistant-modes):not(.ms-assistant-board):not(script):not(style) {
    display: none !important;
}
.ms-assistant-modes {
    height: 30px !important;
    line-height: 30px !important;
    margin: 0 !important;
    white-space: nowrap;
}
body.ms-assistant-playing .ms-assistant-modes { display: none !important; }
.ms-assistant-board { margin: 0 auto !important; }
.ms-assistant-board > tbody > tr > td { padding: 4px !important; }
#p42 { height: 34px !important; }
#paf { display: block !important; margin-top: 4px !important; }
'''


class GameBrowser:
    def __init__(self, stop, headless=False):
        self.stop = stop
        self.headless = headless
        self.runtime = None
        self.browser = None
        self.page = None
        self.native = None
        self.total_mines = None
        self.title = 'Minesweeper Assistant ' + uuid.uuid4().hex[:8]

    def open(self):
        self.runtime = sync_playwright().start()
        failures = []
        for channel in ('msedge', 'chrome', None):
            try:
                self.browser = self.runtime.chromium.launch(
                    channel=channel, headless=self.headless,
                    args=['--start-maximized', '--disable-background-timer-throttling'])
                break
            except PlaywrightError as exc:
                failures.append(str(exc).splitlines()[0])
        if not self.browser:
            raise RuntimeError('未找到可用浏览器。安装 Edge / Chrome，或运行：'
                               'python -m playwright install chromium\n' + '\n'.join(failures))
        context = self.browser.new_context(
            no_viewport=not self.headless,
            viewport={'width': 1280, 'height': 900} if self.headless else None,
            device_scale_factor=1 if self.headless else None,
        )
        context.set_default_timeout(5000)
        # A local demonstration: do not submit automated results to the score service.
        def route_request(route):
            request = route.request
            host = urlsplit(request.url).hostname
            if request.method != 'GET' or host not in ('www.minesweeper.cn', 'minesweeper.cn'):
                route.abort()
            else:
                route.continue_()
        context.route('**/*', route_request)
        script = (ASSETS / 'observer.js').read_text(encoding='utf-8')
        script = script.replace('__SPRITES__', (ASSETS / 'sprites.json').read_text(encoding='utf-8'))
        context.add_init_script(script=script)
        self.page = context.new_page()
        self.page.on('dialog', lambda dialog: dialog.accept())
        self.page.goto(URL, wait_until='domcontentloaded', timeout=30000)
        self.page.wait_for_function('window.__msVisibleSnapshot?.() !== null', timeout=15000)
        self.page.evaluate('(title) => { document.title = title; }', self.title)

    def start_game(self, mode, real_mouse=False):
        self.check()
        self.native = None
        self.prepare_window()
        # Restore the settings area briefly, in case this is a subsequent game.
        self.page.evaluate('''() => {
            document.getElementById('ms-assistant-layout')?.remove();
            document.body.classList.remove('ms-assistant-playing');
        }''')
        # All controls are ordinary UI interactions, never internal game functions.
        self.page.locator('#af').uncheck()
        self.prepare_board_view()
        self.page.locator(f'#c{MODES[mode]}').click()
        self.page.wait_for_function('window.__msVisibleSnapshot?.()?.cells.every(v => v === -1)')
        self.page.evaluate('''() => {
            document.body.classList.add('ms-assistant-playing');
            window.scrollTo(0, 0);
        }''')
        fits = self.page.locator('#paf').evaluate('''canvas => {
            const r = canvas.getBoundingClientRect();
            return r.left >= 0 && r.top >= 0 &&
                   r.right <= innerWidth && r.bottom <= innerHeight;
        }''')
        if not fits:
            raise BoardError('棋盘无法完整放入当前屏幕，请提高显示分辨率或降低系统缩放后重试。')
        self.total_mines = None
        board = self.snapshot()
        if real_mouse:
            self.page.bring_to_front()
            self.native = NativeMouse(self.title, self.stop)
        return board

    def prepare_window(self):
        """Maximize the actual page window, including reused/restored windows."""
        self.check()
        if not self.headless:
            session = self.page.context.new_cdp_session(self.page)
            try:
                window = session.send('Browser.getWindowForTarget')
                window_id = window['windowId']
                # A minimized/fullscreen window must first return to normal.
                if window['bounds']['windowState'] in ('minimized', 'fullscreen'):
                    session.send('Browser.setWindowBounds', {
                        'windowId': window_id, 'bounds': {'windowState': 'normal'}})
                session.send('Browser.setWindowBounds', {
                    'windowId': window_id, 'bounds': {'windowState': 'maximized'}})
            finally:
                session.detach()
            self.page.bring_to_front()
        # Native window resizing is asynchronous. Let the viewport settle before
        # the site's difficulty button computes the new board dimensions.
        self.page.evaluate('''async () => {
            let previous = '', stable = 0;
            const deadline = performance.now() + 2000;
            while (stable < 6 && performance.now() < deadline) {
                await new Promise(resolve => setTimeout(resolve, 30));
                const current = `${innerWidth}x${innerHeight}`;
                stable = current === previous ? stable + 1 : 0;
                previous = current;
            }
        }''')
        self.check()

    def prepare_board_view(self):
        self.page.evaluate('''css => {
            const canvas = document.getElementById('paf');
            const modes = document.getElementById('c1').parentElement;
            const board = canvas.closest('table');
            if (board.parentElement !== document.body || modes.parentElement !== document.body)
                throw new Error('网页布局发生变化，无法安全调整棋盘显示');
            modes.classList.add('ms-assistant-modes');
            board.classList.add('ms-assistant-board');
            const style = document.createElement('style');
            style.id = 'ms-assistant-layout';
            style.textContent = css;
            document.head.appendChild(style);
            window.scrollTo(0, 0);
        }''', BOARD_VIEW_CSS)

    def snapshot(self):
        self.check()
        data = self.page.evaluate('window.__msVisibleSnapshot()')
        if not data:
            raise BoardError('尚未得到完整的可见棋盘，请重新开始')
        if self.total_mines is None:
            if any(v != UNKNOWN for v in data['cells']):
                raise BoardError('必须从未点击的新棋盘读取公开雷数')
            self.total_mines = data['remaining']
        # On victory the website intentionally displays the ORIGINAL total again.
        if data['status'] == 'playing' and data['remaining'] + data['cells'].count(FLAG) != self.total_mines:
            raise BoardError('公开雷数发生变化，棋盘可能已被手动重置')
        return Board(data['width'], data['height'], self.total_mines,
                     tuple(data['cells']), data['status'])

    def click_cell(self, cell, board, flag=False, show_pointer=True):
        self.check()
        row, col = divmod(cell, board.width)
        if board.cells[cell] != UNKNOWN:
            raise BoardError('只允许操作尚未打开且未插旗的格子')
        # Keep the target visible even if a full-screen board extends below the fold.
        geometry = self.page.evaluate('''({row, col}) => {
          const c = document.getElementById('paf');
          let r = c.getBoundingClientRect();
          let x = r.left + c.clientLeft + col * 25 + 12.5;
          let y = r.top + c.clientTop + row * 25 + 12.5;
          if (y < 10 || y > innerHeight - 10 || x < 10 || x > innerWidth - 10) {
            window.scrollBy(x - innerWidth / 2, y - innerHeight / 2);
            r = c.getBoundingClientRect();
            x = r.left + c.clientLeft + col * 25 + 12.5;
            y = r.top + c.clientTop + row * 25 + 12.5;
          }
          const hit = document.elementFromPoint(x, y);
          if (hit !== c) throw new Error('棋盘被遮挡或坐标不在可见区域');
          return {x, y, width: innerWidth, height: innerHeight};
        }''', {'row': row, 'col': col})
        if show_pointer:
            self.page.evaluate('p => window.__msShowPointer(p)',
                               dict(x=geometry['x'], y=geometry['y'], flag=flag))
        self.check()
        if self.native:
            self.native.move_to(geometry['x'], geometry['y'], geometry)
        self.check()
        self.page.mouse.click(geometry['x'], geometry['y'], button='right' if flag else 'left')
        after = self.snapshot()
        if after.cells[cell] == UNKNOWN and after.status == 'playing':
            raise BoardError('点击未生效，已停止；请勿在运行中改变网页或缩放')
        return after

    def check(self):
        if self.stop.is_set():
            raise Stopped()

    def close(self):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.runtime:
                self.runtime.stop()
