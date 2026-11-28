/* Records rendered output ONLY. Never reads the game's variables or mine array.
 * __SPRITES__ contains fingerprints of public, fixed GIF assets from gfs1.js.
 * Matching a drawImage source is not pixel/OCR recognition. Unknown assets fail closed.
 */
(() => {
  'use strict';
  const sprites = __SPRITES__;
  const states = new WeakMap();
  const hashes = new Map();
  let revision = 0;
  let marker;
  function fingerprint(src) {
    if (hashes.has(src)) return hashes.get(src);
    let h = 2166136261;
    for (let i = 0; i < src.length; i++) h = Math.imul(h ^ src.charCodeAt(i), 16777619);
    const result = String(h >>> 0);
    hashes.set(src, result);
    return result;
  }
  function state(canvas) {
    let s = states.get(canvas);
    if (!s || s.width !== canvas.width || s.height !== canvas.height) {
      s = {width: canvas.width, height: canvas.height, values: {}, error: null};
      states.set(canvas, s);
    }
    return s;
  }
  // Canvas attribute assignment clears pixels even when the dimensions are unchanged.
  for (const key of ['width', 'height']) {
    const descriptor = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, key);
    Object.defineProperty(HTMLCanvasElement.prototype, key, {
      ...descriptor,
      set(value) {
        descriptor.set.call(this, value);
        states.delete(this);
        revision++;
      }
    });
  }
  const draw = CanvasRenderingContext2D.prototype.drawImage;
  CanvasRenderingContext2D.prototype.drawImage = function(image, ...args) {
    const result = Reflect.apply(draw, this, [image, ...args]);
    const canvas = this.canvas;
    if (canvas.id !== 'paf' && canvas.id !== 'rm') return result;
    const s = state(canvas);
    // This site draws unscaled 25x25 cell assets / 13x23 counter digits.
    if (args.length !== 2 || !image.complete || !image.naturalWidth) {
      s.error = '绘图格式变化或图片尚未加载';
      return result;
    }
    const [x, y] = args;
    const board = canvas.id === 'paf';
    const unit = board ? 25 : 13;
    const key = fingerprint(image.currentSrc || image.src || '');
    const value = (board ? sprites.board : sprites.digits)[key];
    if (value === undefined || x % unit !== 0 || y % (board ? 25 : 23) !== 0) {
      s.error = '出现未知的公开图案或格子尺寸；请更新网站适配器';
      return result;
    }
    const index = board ? (y / 25) * (canvas.width / 25) + x / 25 : x / 13;
    s.values[index] = value;
    revision++;
    return result;
  };
  Object.defineProperty(window, '__msVisibleSnapshot', {value: () => {
    const canvas = document.getElementById('paf');
    const counter = document.getElementById('rm');
    const face = document.getElementById('face');
    if (!canvas || !counter || !face || !canvas.width) return null;
    const s = state(canvas), d = state(counter);
    if (s.error || d.error) throw new Error(s.error || d.error);
    const width = canvas.width / 25, height = canvas.height / 25;
    if (!Number.isInteger(width) || !Number.isInteger(height)) throw new Error('格子尺寸已变化');
    const cells = Array.from({length: width * height}, (_, i) => s.values[i] ?? -99);
    const digits = Array.from({length: counter.width / 13}, (_, i) => d.values[i]);
    const status = sprites.faces[fingerprint(face.currentSrc || face.src || '')];
    if (cells.includes(-99) || digits.some(v => v === undefined) || !status) return null;
    return {width, height, cells, remaining: Number(digits.join('')), status, revision};
  }});
  Object.defineProperty(window, '__msShowPointer', {value: ({x, y, flag}) => {
    if (!marker) {
      marker = document.createElement('div');
      marker.style.cssText = 'position:fixed;width:18px;height:18px;border:3px solid;' +
        'border-radius:50%;pointer-events:none;z-index:2147483647;box-sizing:border-box;' +
        'transform:translate(-50%,-50%);box-shadow:0 0 0 2px white;';
      document.documentElement.appendChild(marker);
    }
    marker.style.left = x + 'px';
    marker.style.top = y + 'px';
    marker.style.borderColor = flag ? '#f59e0b' : '#0ea5e9';
  }});
})();
