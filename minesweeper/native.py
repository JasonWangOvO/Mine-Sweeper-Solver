"""Optional Windows cursor FOLLOWING. Actual clicks are sent by the browser.

No screenshots, OCR, OS mouse-button injection, or keyboard recording.
"""
import ctypes
import sys
import time
from ctypes import wintypes

from .model import Stopped


def enable_dpi_awareness():
    if sys.platform == 'win32':
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (OSError, AttributeError):
            pass


def emergency_pressed():
    if sys.platform != 'win32':
        return False
    return any(ctypes.windll.user32.GetAsyncKeyState(key) & 0x8000 for key in (0x1B, 0x77))


class NativeMouse:
    def __init__(self, title, stop):
        if sys.platform != 'win32':
            raise RuntimeError('真实鼠标模式仅支持 Windows')
        self.stop = stop
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.user.GetForegroundWindow.restype = wintypes.HWND
        self.user.IsWindow.argtypes = [wintypes.HWND]
        self.user.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        self.user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self.user.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self.callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.user.EnumWindows.argtypes = [self.callback_type, wintypes.LPARAM]
        self.user.EnumChildWindows.argtypes = [wintypes.HWND, self.callback_type, wintypes.LPARAM]
        windows = []

        @self.callback_type
        def collect(hwnd, _):
            size = self.user.GetWindowTextLengthW(hwnd) + 1
            text = ctypes.create_unicode_buffer(size)
            self.user.GetWindowTextW(hwnd, text, size)
            if title in text.value and self.user.IsWindowVisible(hwnd):
                windows.append(hwnd)
            return True

        # Chromium's native title bar can lag document.title by a few frames.
        deadline = time.monotonic() + 3
        while True:
            if self.stop.is_set() or emergency_pressed():
                raise Stopped()
            windows.clear()
            self.user.EnumWindows(collect, 0)
            if len(windows) == 1 or time.monotonic() >= deadline:
                break
            self.stop.wait(0.04)
        if len(windows) != 1:
            raise RuntimeError('无法唯一定位专用扫雷浏览器窗口；请使用浏览器点击模式')
        self.hwnd = windows[0]
        # SW_RESTORE (9) would undo the maximization performed before board setup.
        self.user.ShowWindow(self.hwnd, 3)  # SW_MAXIMIZE
        self.user.SetForegroundWindow(self.hwnd)

    def move_to(self, x, y, viewport):
        self.check()
        children = []

        @self.callback_type
        def collect(hwnd, _):
            name = ctypes.create_unicode_buffer(256)
            self.user.GetClassNameW(hwnd, name, 256)
            if name.value == 'Chrome_RenderWidgetHostHWND' and self.user.IsWindowVisible(hwnd):
                rect = wintypes.RECT()
                self.user.GetClientRect(hwnd, ctypes.byref(rect))
                if rect.right > 100 and rect.bottom > 100:
                    children.append((hwnd, rect))
            return True

        self.user.EnumChildWindows(self.hwnd, collect, 0)
        if len(children) != 1:
            raise RuntimeError('无法安全定位浏览器内容区；请使用浏览器点击模式')
        hwnd, rect = children[0]
        origin = wintypes.POINT(0, 0)
        if not self.user.ClientToScreen(hwnd, ctypes.byref(origin)):
            raise RuntimeError('读取浏览器窗口位置失败')
        sx, sy = rect.right / viewport['width'], rect.bottom / viewport['height']
        if abs(sx - sy) > 0.08 or not (0 <= x < viewport['width'] and 0 <= y < viewport['height']):
            raise RuntimeError('浏览器缩放或内容区坐标异常，已停止')
        target_x, target_y = round(origin.x + x * sx), round(origin.y + y * sy)
        cursor = wintypes.POINT()
        self.user.GetCursorPos(ctypes.byref(cursor))
        for step in range(1, 5):
            self.check()
            self.user.SetCursorPos(round(cursor.x + (target_x - cursor.x) * step / 4),
                                   round(cursor.y + (target_y - cursor.y) * step / 4))
            if self.stop.wait(0.007):
                raise Stopped()
        self.check()
        # Only move the desktop cursor. The browser sends the actual click using
        # CSS coordinates, avoiding OS DPI / browser-chrome coordinate errors.

    def check(self):
        if self.stop.is_set() or emergency_pressed():
            raise Stopped()
        if self.user.GetForegroundWindow() != self.hwnd:
            raise RuntimeError('浏览器失去前台焦点，真实鼠标已停止')
        cursor = wintypes.POINT()
        self.user.GetCursorPos(ctypes.byref(cursor))
        if cursor.x <= 2 and cursor.y <= 2:
            raise RuntimeError('鼠标到达屏幕左上角，已触发紧急停止')
