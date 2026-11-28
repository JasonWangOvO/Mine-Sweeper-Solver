"""Run with .venv\Scripts\python.exe app.py (or double-click start.bat)."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, scrolledtext

from minesweeper.native import emergency_pressed, enable_dpi_awareness
from minesweeper.runner import Options, Worker


class App:
    def __init__(self, root):
        self.root = root
        self.root.title('扫雷助手 · 只用可见信息')
        self.root.geometry('650x630')
        self.root.minsize(600, 580)
        self.root.configure(bg='#f3f6fb')
        self.stop = threading.Event()
        self.shutdown = threading.Event()
        self.events = queue.Queue()
        self.running = False
        self.closing = False
        self.started = 0
        self.worker = Worker(self.events, self.stop)
        self.worker.start()
        self.mode = tk.StringVar(value='初级')
        self.backend = tk.StringVar(value='浏览器点击（推荐）')
        self.delay = tk.IntVar(value=25)
        self.guess = tk.BooleanVar(value=True)
        self.pointer = tk.BooleanVar(value=True)
        self.audit = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value='就绪 · 启动会打开专用浏览器并开始新棋盘')
        self.stats = tk.StringVar(value='点击 0 次    猜测 0 次    用时 0.0 秒')
        self.build()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<Escape>', lambda _: self.request_stop())
        root.bind('<F8>', lambda _: self.request_stop())
        threading.Thread(target=self.hotkeys, daemon=True, name='emergency-keys').start()
        root.after(60, self.poll)

    def build(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        style.configure('TFrame', background='#f3f6fb')
        style.configure('TLabel', background='#f3f6fb', foreground='#17243b')
        style.configure('TCheckbutton', background='#f3f6fb')
        style.configure('Start.TButton', font=('Microsoft YaHei UI', 11, 'bold'), padding=10)
        outer = ttk.Frame(self.root, padding=22)
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='扫雷助手', font=('Microsoft YaHei UI', 23, 'bold')).pack(anchor='w')
        ttk.Label(outer, text='观察可见数字 → 逻辑推理 → 概率猜测 → 网页点击',
                  foreground='#52627a').pack(anchor='w', pady=(3, 18))
        form = ttk.Frame(outer)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text='难度').grid(row=0, column=0, sticky='w', padx=(0, 20), pady=5)
        self.mode_box = ttk.Combobox(form, textvariable=self.mode, values=['初级', '中级', '高级', '满屏'], state='readonly')
        self.mode_box.grid(row=0, column=1, sticky='ew', pady=5)
        ttk.Label(form, text='点击方式').grid(row=1, column=0, sticky='w', pady=5)
        self.backend_box = ttk.Combobox(form, textvariable=self.backend,
                                        values=['浏览器点击（推荐）', '桌面光标跟随（Windows）'], state='readonly')
        self.backend_box.grid(row=1, column=1, sticky='ew', pady=5)
        ttk.Label(form, text='每步间隔').grid(row=2, column=0, sticky='w', pady=5)
        timing = ttk.Frame(form)
        timing.grid(row=2, column=1, sticky='ew', pady=5)
        self.delay_box = ttk.Spinbox(timing, from_=0, to=2000, increment=10, textvariable=self.delay, width=8)
        self.delay_box.pack(side='left')
        ttk.Label(timing, text=' 毫秒（0 最快；50–150 便于观察）').pack(side='left')
        self.checks = []
        for text, variable in [('允许猜雷（关闭后在需要猜测时停止）', self.guess),
                               ('在网页上显示点击位置', self.pointer),
                               ('保存可见棋盘与推理记录到 logs/', self.audit)]:
            box = ttk.Checkbutton(outer, text=text, variable=variable)
            box.pack(anchor='w', pady=3)
            self.checks.append(box)
        buttons = ttk.Frame(outer)
        buttons.pack(fill='x', pady=(15, 10))
        self.start_button = ttk.Button(buttons, text='启动 / 新开一局', command=self.start, style='Start.TButton')
        self.start_button.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.stop_button = ttk.Button(buttons, text='停止  Esc / F8', command=self.request_stop, state='disabled', padding=10)
        self.stop_button.pack(side='left', fill='x', expand=True)
        ttk.Label(outer, textvariable=self.status, wraplength=580, foreground='#146b83').pack(anchor='w', pady=(4, 6))
        ttk.Label(outer, textvariable=self.stats).pack(anchor='w', pady=(0, 10))
        self.log = scrolledtext.ScrolledText(outer, height=10, font=('Microsoft YaHei UI', 9),
                                           bg='#ffffff', fg='#34445b', relief='flat', state='disabled', wrap='word')
        self.log.pack(fill='both', expand=True)
        self.add_log('只读取绘制出来的图案，不读取隐藏雷阵，不使用截图识别。')
        self.add_log('启动后浏览器自动最大化，助手自动最小化；可从任务栏恢复助手。')
        self.add_log('光标跟随：光标实际移动，点击由浏览器执行；切换窗口或移至左上角会停止。')
        ttk.Label(outer, text='需要猜雷时可能失败；运行中请勿手动操作棋盘或调整网页缩放。',
                  foreground='#68788d', wraplength=580).pack(anchor='w', pady=(10, 0))

    def add_log(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', time.strftime('%H:%M:%S') + '  ' + text + '\n')
        if int(self.log.index('end-1c').split('.')[0]) > 700:
            self.log.delete('1.0', '100.0')
        self.log.see('end')
        self.log.configure(state='disabled')

    def set_running(self, running):
        self.running = running
        self.start_button.configure(state='disabled' if running else 'normal')
        self.stop_button.configure(state='normal' if running else 'disabled')
        for box in (self.mode_box, self.backend_box):
            box.configure(state='disabled' if running else 'readonly')
        for box in (self.delay_box, *self.checks):
            box.configure(state='disabled' if running else 'normal')

    def start(self):
        if self.running:
            return
        try:
            delay = self.delay.get()
            if not 0 <= delay <= 2000:
                raise ValueError()
        except (ValueError, tk.TclError):
            self.status.set('每步间隔请输入 0–2000 的整数。')
            return
        self.stop.clear()
        self.set_running(True)
        self.started = time.monotonic()
        self.status.set('正在准备浏览器…… Esc / F8 可随时停止')
        # Keep the board unobstructed for both click backends. The global hotkey
        # thread keeps running while Tk is minimized. Do not pop up on completion.
        self.root.iconify()
        self.worker.commands.put(('start', Options(
            self.mode.get(), delay, self.backend.get().startswith('桌面'),
            self.guess.get(), self.pointer.get(), self.audit.get())))

    def request_stop(self):
        if self.running:
            self.stop.set()
            self.status.set('正在停止……')

    def hotkeys(self):
        was_pressed = False
        while not self.shutdown.wait(0.015):
            pressed = emergency_pressed()
            if pressed and not was_pressed and self.running:
                self.stop.set()  # Never touch Tk widgets from this thread.
                self.events.put(('log', '收到全局紧急停止键。'))
            was_pressed = pressed

    def poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == 'log':
                    self.add_log(payload)
                elif kind == 'stats':
                    self.stats.set(f"点击 {payload['clicks']} 次    猜测 {payload['guesses']} 次    "
                                   f"用时 {payload['seconds']:.1f} 秒    "
                                   f"已开 {payload['opened']}/{payload['safe_total']}")
                    self.status.set('正在解题…… Esc / F8 可随时停止')
                elif kind == 'done':
                    label = {'won': '成功完成', 'lost': '本局踩雷', 'needs_guess': '已停在需要猜测的位置'}[payload['status']]
                    self.status.set(f"{label} · {payload['seconds']:.2f} 秒 · 猜测 {payload['guesses']} 次")
                    self.add_log(self.status.get())
                    self.set_running(False)
                elif kind in ('stopped', 'error'):
                    self.status.set(payload if kind == 'stopped' else '运行失败，详情见日志。')
                    self.add_log(payload)
                    self.set_running(False)
                    if not self.closing:
                        self.root.deiconify()
        except queue.Empty:
            pass
        if self.closing and not self.worker.is_alive():
            self.shutdown.set()
            self.root.destroy()
            return
        self.root.after(60, self.poll)

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.stop.set()
        self.start_button.configure(state='disabled')
        self.status.set('正在停止并关闭专用浏览器……')
        self.worker.commands.put(('quit', None))


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
