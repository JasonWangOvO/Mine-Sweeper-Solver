"""Synthetic rendered scenes, with poisoned hidden state, never a live mine array."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright, Error

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as runtime:
        browser = None
        for channel in ('msedge', 'chrome', None):
            try:
                browser = runtime.chromium.launch(channel=channel, headless=True)
                break
            except Error:
                pass
        if browser is None:
            pytest.skip('Browser integration tests need Edge, Chrome, or playwright install chromium')
        yield browser
        browser.close()


@pytest.fixture
def scene(browser):
    context = browser.new_context()
    script = (ROOT / 'minesweeper/observer.js').read_text(encoding='utf-8')
    script = script.replace('__SPRITES__', (ROOT / 'minesweeper/sprites.json').read_text())
    context.add_init_script(script=script)
    page = context.new_page()
    page.goto('data:text/html,<canvas id="paf" width="75" height="25"></canvas>'
              '<canvas id="rm" width="39" height="23"></canvas><img id="face">')
    assets = json.loads((ROOT / 'tests/public_assets.json').read_text())
    page.evaluate('''async assets => {
      window.testImages = {};
      for (const [name, src] of Object.entries(assets)) {
        const img = new Image(); img.src = src; await img.decode(); testImages[name] = img;
      }
      // Any accidental hidden-board access must crash this test.
      Object.defineProperty(window, 'm', {get() {throw new Error('HIDDEN DATA ACCESS');}});
      const board = document.getElementById('paf').getContext('2d');
      for (let i=0;i<3;i++) board.drawImage(testImages.sgf0, i*25, 0);
      const digits = document.getElementById('rm').getContext('2d');
      digits.drawImage(testImages.dgf0, 0, 0);
      digits.drawImage(testImages.dgf0, 13, 0);
      digits.drawImage(testImages.dgf1, 26, 0);
      document.getElementById('face').src = assets.fgf0;
    }''', assets)
    yield page
    context.close()


def test_observer_only_knows_rendered_cells(scene):
    before = scene.evaluate('window.__msVisibleSnapshot()')
    assert before['cells'] == [-1, -1, -1]
    assert before['remaining'] == 1 and before['status'] == 'playing'
    scene.evaluate("document.getElementById('paf').getContext('2d').drawImage(testImages.bgf1, 25, 0)")
    after = scene.evaluate('window.__msVisibleSnapshot()')
    assert after['cells'] == [-1, 1, -1]


def test_reset_cannot_reuse_previously_visible_numbers(scene):
    scene.evaluate("document.getElementById('paf').width = 75")
    assert scene.evaluate('window.__msVisibleSnapshot()') is None


def test_unknown_draw_format_fails_closed(scene):
    scene.evaluate("document.getElementById('paf').getContext('2d').drawImage(testImages.sgf0, 0, 0, 25, 25)")
    with pytest.raises(Error, match='绘图格式变化'):
        scene.evaluate('window.__msVisibleSnapshot()')


def test_visible_victory_face(scene):
    scene.evaluate("document.getElementById('face').src = testImages.fgf1.src")
    scene.wait_for_function("document.getElementById('face').complete")
    assert scene.evaluate('window.__msVisibleSnapshot()')['status'] == 'won'


def test_browser_accepts_counter_reset_after_victory():
    from threading import Event
    from minesweeper.browser import GameBrowser
    class Page:
        def evaluate(self, script):
            return {'width': 3, 'height': 1, 'cells': [0, 1, -2], 'status': 'won', 'remaining': 1}
    game = GameBrowser(Event())
    game.page = Page()
    game.total_mines = 1
    assert game.snapshot().status == 'won'
