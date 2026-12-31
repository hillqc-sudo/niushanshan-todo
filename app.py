"""
牛闪闪办公 · 职场王者 —— 牛闪闪待办（桌面待办事项 + 紧急面板）
打包入口：PyInstaller 生成独立 exe。
外壳职责：
  1. 系统托盘（右键面板）：新建便签 / 已完成记录 / 演示模式，隐藏全部 / 开机自启 / 退出 / 访问官网 / 版权说明 / 检查更新
  2. 单实例锁（只允许开一个）
  3. 以 Edge App 模式启动界面本体 todo-app.html
  4. 本机 IPC（127.0.0.1 随机端口）：托盘指令 → 页面（轮询 /poll 取指令）
数据保存在 %LOCALAPPDATA%\\NiushanshanTodoApp（首次启动时若存在旧目录 WorkBuddyTodoApp 会自动迁移）。
"""
import ctypes
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import winreg
from ctypes import wintypes

APP_NAME = "牛闪闪办公 · 职场王者"
APP_SHORT = "牛闪闪待办"
APP_TITLE = "待办事项"
VERSION = "2.2.9"
COPYRIGHT_LINE = "版权所有 © 2027 牛闪闪办公 职场王者 所有"
NON_COMMERCIAL = "用途声明：本软件仅供个人非商业使用；未经著作权人书面授权，不得用于任何商业用途、可随意复制传播。"
WEBSITE = "https://www.aiofficezl.com"
WEBSITE_TEXT = "www.aiofficezl.com"
VERSION_URL = WEBSITE + "/version.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "NiushanShanTodoApp"

BASE_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
if getattr(sys, "frozen", False):
    RES_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    RES_DIR = BASE_DIR if os.path.exists(os.path.join(BASE_DIR, "todo-app.html")) else os.path.join(BASE_DIR, "build_assets")

HTML_PATH = os.path.join(RES_DIR, "todo-app.html")
ICO_PATH = os.path.join(RES_DIR, "app.ico")
TRAY_PATH = os.path.join(RES_DIR, "tray.png")
PS_PATH = os.path.join(RES_DIR, "pin-note.ps1")

DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "NiushanshanTodoApp")
LEGACY_DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "WorkBuddyTodoApp")
LOG_PATH = os.path.join(DATA_DIR, "_shell.log")
OPACITY_PATH = os.path.join(DATA_DIR, "_opacity.txt")
WINDOW_TITLES = ("待办事项", "紧急待办", "提问 AI")

STATE = {"demo": False, "last_launch": 0.0, "ipc": None, "opacity": 1.0, "opacity_locked": False}


def log(msg):
    line = "[todo] " + str(msg)
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + line + "\n")
    except Exception:
        pass


def migrate_legacy_data_dir():
    """旧版数据目录 WorkBuddyTodoApp 存在且新目录不存在时，自动迁移到 NiushanshanTodoApp。"""
    try:
        if os.path.exists(DATA_DIR) or not os.path.isdir(LEGACY_DATA_DIR):
            return
        try:
            os.rename(LEGACY_DATA_DIR, DATA_DIR)
            log("data dir migrated: %s -> %s" % (LEGACY_DATA_DIR, DATA_DIR))
            return
        except Exception:
            pass
        try:
            shutil.copytree(LEGACY_DATA_DIR, DATA_DIR)
            log("data dir copied: %s -> %s" % (LEGACY_DATA_DIR, DATA_DIR))
        except Exception:
            pass
    except Exception:
        pass


def msgbox(text, title=APP_NAME, flags=0x40):
    try:
        return ctypes.windll.user32.MessageBoxW(None, str(text), str(title), flags)
    except Exception:
        return 0


# ---------------------------------------------------------------- Win32
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
_k32.CreateMutexW.restype = ctypes.c_void_p
_k32.CloseHandle.argtypes = [ctypes.c_void_p]

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
_u32.FindWindowW.restype = ctypes.c_void_p
_u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
_u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
_u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
_u32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
_u32.GetClassNameW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
_u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
_u32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM), wintypes.LPARAM]
_u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

# 窗口透明度 / 最小化
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
if hasattr(_u32, "GetWindowLongPtrW"):
    _u32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.GetWindowLongPtrW.restype = ctypes.c_longlong
    _u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
    _u32.SetWindowLongPtrW.restype = ctypes.c_longlong
else:
    _u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.GetWindowLongW.restype = ctypes.c_long
    _u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _u32.SetWindowLongW.restype = ctypes.c_long
_u32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, ctypes.c_uint, ctypes.c_ubyte, ctypes.c_uint]
_u32.SetLayeredWindowAttributes.restype = ctypes.c_bool
_u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_uint]
_u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_u32.SystemParametersInfoW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
_u32.GetSystemMetrics.argtypes = [ctypes.c_int]
_u32.GetSystemMetrics.restype = ctypes.c_int

_MUTEX_NAME = "Global\\NiushanShanTodoApp_SingleInstance_Mutex_v1"
_mutex_handle = None

SW_HIDE = 0
SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9


def acquire_single_instance():
    """True = 取得唯一实例；False = 已有实例在运行。"""
    global _mutex_handle
    try:
        ctypes.set_last_error(0)
        handle = _k32.CreateMutexW(None, True, _MUTEX_NAME)
        if not handle:
            return False
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            _k32.CloseHandle(handle)
            return False
        _mutex_handle = handle  # 句柄随进程存活，保持占用
        return True
    except Exception as exc:
        log("mutex check failed: %s" % exc)
        return True


def find_app_windows(visible_only=True):
    """按标题 + Chrome_WidgetWin_1 类名找本程序窗口（可包含演示模式下被隐藏的窗口）。"""
    found = []

    def cb(hwnd, lparam):
        try:
            if (not visible_only) or _u32.IsWindowVisible(hwnd):
                t = ctypes.create_unicode_buffer(512)
                c = ctypes.create_unicode_buffer(256)
                _u32.GetWindowTextW(hwnd, t, 512)
                _u32.GetClassNameW(hwnd, c, 256)
                if t.value in WINDOW_TITLES and c.value == "Chrome_WidgetWin_1":
                    found.append(hwnd)
        except Exception:
            pass
        return True

    try:
        _u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    except Exception as exc:
        log("enum windows failed: %s" % exc)
    return found


def close_app_windows():
    for hwnd in find_app_windows(False):
        try:
            _u32.PostMessageW(hwnd, 0x0010, None, None)  # WM_CLOSE
        except Exception:
            pass


# ---------------------------------------------------------------- 窗口透明度 / 最小化
def _get_style(hwnd):
    try:
        return _u32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) if hasattr(_u32, "GetWindowLongPtrW") else _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    except Exception:
        return 0


def _set_style(hwnd, style):
    try:
        if hasattr(_u32, "SetWindowLongPtrW"):
            _u32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
        else:
            _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    except Exception as exc:
        log("set style failed: %s" % exc)


def load_opacity_setting():
    try:
        with open(OPACITY_PATH, "r", encoding="utf-8") as f:
            v = float(f.read().strip())
        if 0.4 <= v <= 1.0:
            return v
    except Exception:
        pass
    return None


def apply_opacity():
    """把 STATE['opacity'] 应用到全部本程序窗口（整窗 alpha）。"""
    try:
        v = float(STATE.get("opacity", 1.0))
        alpha = max(0, min(255, int(round(v * 255))))
        for hwnd in find_app_windows(False):
            style = _get_style(hwnd)
            if v >= 0.999:
                if style & WS_EX_LAYERED:
                    _set_style(hwnd, style & ~WS_EX_LAYERED)
                    _u32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            else:
                if not (style & WS_EX_LAYERED):
                    _set_style(hwnd, style | WS_EX_LAYERED)
                _u32.SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
    except Exception as exc:
        log("apply opacity failed: %s" % exc)


def set_opacity_value(value):
    try:
        v = float(value)
    except Exception:
        return
    if v > 1.0:  # 允许传百分数（如 85）
        v = v / 100.0
    v = round(max(0.4, min(1.0, v)), 2)
    STATE["opacity"] = v
    STATE["opacity_locked"] = True
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(OPACITY_PATH, "w", encoding="utf-8") as f:
            f.write("%.2f" % v)
    except Exception as exc:
        log("save opacity failed: %s" % exc)
    apply_opacity()
    log("opacity -> %.2f" % v)


def minimize_windows():
    for hwnd in find_app_windows(False):
        try:
            _u32.ShowWindow(hwnd, SW_MINIMIZE)
        except Exception:
            pass
    log("minimize")


# ---------------------------------------------------------------- 窗口尺寸与默认位置
# 紧急面板：与设计稿一致的 340×416，默认出现在屏幕右上区域
MINI_W, MINI_H = 340, 416
AI_W, AI_H = 520, 560
FULL_W, FULL_H = 1080, 620
MINI_ANCHOR_RIGHT = 0.0966  # 距工作区右边约 9.7% 屏宽
MINI_ANCHOR_TOP = 0.0816    # 距工作区上边约 8.2% 屏高


def work_area():
    """当前主屏工作区（不含任务栏），坐标为系统 DIP 逻辑像素。"""
    r = wintypes.RECT()
    try:
        if _u32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            if r.right > r.left and r.bottom > r.top:
                return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    return 0, 0, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)


def mini_rect():
    """紧急面板默认位置与尺寸：右上区域，右侧留白约 9.7%、顶部约 8.2%。"""
    l, t, r, b = work_area()
    w, h = r - l, b - t
    x = r - int(round(w * MINI_ANCHOR_RIGHT)) - MINI_W
    y = t + int(round(h * MINI_ANCHOR_TOP))
    x = max(l, min(x, r - MINI_W))
    y = max(t, min(y, b - MINI_H))
    return x, y, MINI_W, MINI_H


def window_rect(hwnd):
    r = wintypes.RECT()
    try:
        _u32.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return 0, 0, 0, 0


def place_window(mode="mini", hwnd=None):
    """摆放主窗口：mini=回到默认位置与 340×416；full=1080×620 并保证不超出屏幕；fit=只把窗口挪回屏内。"""
    wins = [hwnd] if hwnd else find_app_windows(False)
    if not wins:
        return False
    h = wins[0]
    l, t, r, b = work_area()
    if mode == "mini":
        x, y, w, hh = mini_rect()
        try:
            _u32.SetWindowPos(h, None, x, y, w, hh, SWP_NOZORDER | SWP_NOACTIVATE)
            log("place mini -> %d,%d %dx%d" % (x, y, w, hh))
        except Exception as exc:
            log("place mini failed: %s" % exc)
        return True
    cur = window_rect(h)
    if mode == "full":
        cw, ch = FULL_W, FULL_H
    else:
        cw, ch = cur[2] - cur[0], cur[3] - cur[1]
    x = min(max(cur[0], l), max(l, r - cw))
    y = min(max(cur[1], t), max(t, b - ch))
    flags = SWP_NOZORDER | SWP_NOACTIVATE | (SWP_NOSIZE if mode != "full" else 0)
    try:
        _u32.SetWindowPos(h, None, x, y, cw, ch, flags)
        log("place %s -> %d,%d %dx%d" % (mode, x, y, cw, ch))
    except Exception as exc:
        log("place %s failed: %s" % (mode, exc))
    return True


def _enforce_mini_geometry():
    """Chromium 可能按上次的窗口位置/尺寸恢复，窗口出现后把它摆回默认锚点与 340×416。"""
    for _ in range(28):
        wins = find_app_windows(False)
        if wins:
            place_window("mini", wins[0])
            time.sleep(0.7)
            wins = find_app_windows(False)
            if wins:
                place_window("mini", wins[0])  # 再补一次，防止浏览器初始化结束时写回旧位置
            return True
        time.sleep(0.25)
    return False


# ---------------------------------------------------------------- 本机 IPC
class IPC:
    """托盘 ↔ 页面 的本机通道：页面每 0.7 秒 GET /poll 取一次指令队列。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.cmds = []
        self.port = 0
        self._server = None

    def start(self):
        ipc = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _send(self, code, body=b""):
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    pass

            def do_GET(self):
                try:
                    parsed = urllib.parse.urlparse(self.path)
                    if parsed.path == "/poll":
                        with ipc.lock:
                            cmds = ipc.cmds[:]
                            ipc.cmds = []
                        payload = json.dumps({
                            "v": VERSION, "demo": STATE["demo"], "cmds": cmds,
                            "opacity": STATE["opacity"], "opacityLocked": bool(STATE["opacity_locked"]),
                        }).encode("utf-8")
                        self._send(200, payload)
                    elif parsed.path == "/opacity":
                        qs = urllib.parse.parse_qs(parsed.query)
                        try:
                            set_opacity_value((qs.get("value") or ["1"])[0])
                        except Exception as exc:
                            log("opacity route failed: %s" % exc)
                        self._send(200, json.dumps({"ok": True, "opacity": STATE["opacity"]}).encode("utf-8"))
                    elif parsed.path == "/win":
                        qs = urllib.parse.parse_qs(parsed.query)
                        op = (qs.get("op") or [""])[0]
                        if op == "min":
                            minimize_windows()
                        elif op == "place":
                            mode = (qs.get("mode") or ["mini"])[0]
                            place_window(mode if mode in ("mini", "full", "fit") else "mini")
                        self._send(200, b'{"ok":true}')
                    elif parsed.path == "/ack":
                        log("ipc ack: %s" % parsed.query[:200])
                        self._send(200, b'{"ok":true}')
                    elif parsed.path == "/ping":
                        log("ipc ping: %s" % parsed.query[:200])
                        self._send(200, b'{"ok":true}')
                    else:
                        self._send(404, b"{}")
                except Exception as exc:
                    log("ipc handler error: %s" % exc)
                    self._send(500, b"{}")

        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            srv.daemon_threads = True
            self._server = srv
            self.port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            log("ipc listening on 127.0.0.1:%d" % self.port)
        except Exception as exc:
            log("ipc start failed: %s" % exc)

    def push(self, name):
        with self.lock:
            self.cmds.append(name)
        log("ipc push: %s" % name)

    def stop(self):
        try:
            if self._server:
                self._server.shutdown()
        except Exception:
            pass


# ---------------------------------------------------------------- 启动窗口
def find_edge():
    keys = ("ProgramFiles(x86)", "ProgramFiles", "ProgramFiles(Arm)", "LOCALAPPDATA")
    for key in keys:
        base = os.environ.get(key, "")
        if not base:
            continue
        p = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
        if os.path.isfile(p):
            return p
    return "msedge"


def html_url(mini=False):
    parts = []
    if mini:
        parts.append("mini=1")
    ipc = STATE.get("ipc")
    if ipc:
        parts.append("ipc=%d" % ipc.port)
    url = "file:///" + HTML_PATH.replace("\\", "/")
    return url + ("?" + "&".join(parts) if parts else "")


def launch_window(mini=True):
    url = html_url(mini)
    l, t, r, b = work_area()
    if mini:
        x, y, w, h = mini_rect()
    else:
        w, h = FULL_W, FULL_H
        x = max(l, (r - w) // 2)
        y = max(t, (b - h) // 2)
    args = [
        find_edge(),
        "--user-data-dir=" + DATA_DIR,
        "--app=" + url,
        "--window-size=%d,%d" % (w, h),
        "--window-position=%d,%d" % (x, y),
        "--no-first-run",
        "--no-default-browser-check",
    ]
    try:
        subprocess.Popen(args, close_fds=True)
        STATE["last_launch"] = time.time()
        log("launched: mini=%s url=%s pos=%d,%d size=%dx%d" % (mini, url, x, y, w, h))
        try:  # 窗口出现后按已保存的透明度应用（若之前设置过）
            timer = threading.Timer(2.6, apply_opacity)
            timer.daemon = True
            timer.start()
        except Exception:
            pass
        if mini:
            try:  # 窗口出现后摆回默认位置与尺寸（防止浏览器按上次的窗口位置恢复）
                threading.Thread(target=_enforce_mini_geometry, daemon=True).start()
            except Exception:
                pass
        return True
    except Exception as exc:
        log("launch failed: %s" % exc)
        try:
            os.startfile(url)
            return True
        except Exception as exc2:
            log("fallback failed: %s" % exc2)
            msgbox("无法启动界面：%s" % exc, APP_NAME, 0x10)
            return False


def set_topmost(on=True):
    """调用随程序附带的置顶脚本，保持与原 VBS 启动器一致的桌面常驻行为。"""
    if not os.path.exists(PS_PATH):
        return
    try:
        subprocess.Popen(
            [
                "powershell.exe", "-NoProfile", "-WindowStyle", "Hidden",
                "-ExecutionPolicy", "Bypass", "-File", PS_PATH,
                "-Mode", "on" if on else "off",
            ],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            close_fds=True,
        )
        log("topmost %s" % ("on" if on else "off"))
    except Exception as exc:
        log("topmost failed: %s" % exc)


def hide_all_windows():
    for hwnd in find_app_windows(False):
        try:
            _u32.ShowWindow(hwnd, SW_HIDE)
        except Exception:
            pass


def any_visible_window():
    wins = find_app_windows(True)
    if wins:
        try:
            _u32.ShowWindow(wins[0], SW_RESTORE)
            _u32.SetForegroundWindow(wins[0])
        except Exception:
            pass
        return True
    return False


def wake_window():
    """让主窗口可见；不存在则拉起（紧急面板形态）。演示模式下先退出演示。"""
    if STATE["demo"]:
        STATE["demo"] = False
        ipc = STATE.get("ipc")
        if ipc:
            ipc.push("demo-off")
        wins = find_app_windows(False)
        if wins:
            for h in wins:
                try:
                    _u32.ShowWindow(h, SW_RESTORE)
                except Exception:
                    pass
            try:
                _u32.SetForegroundWindow(wins[0])
            except Exception:
                pass
            set_topmost(True)
            log("demo off (restored)")
            return
        log("demo off (relaunch)")
    if any_visible_window():
        return
    if time.time() - STATE["last_launch"] > 8:
        launch_window(mini=True)


def cmd_new_note():
    """托盘：新建便签 → 打开完整界面并聚焦输入框。"""
    ipc = STATE.get("ipc")
    if ipc:
        ipc.push("new")
    wake_window()


def cmd_completed():
    """托盘：已完成记录 → 打开完整界面并切到「已完成」视图。"""
    ipc = STATE.get("ipc")
    if ipc:
        ipc.push("completed")
    wake_window()


def cmd_demo_toggle():
    ipc = STATE.get("ipc")
    if STATE["demo"]:
        STATE["demo"] = False
        if ipc:
            ipc.push("demo-off")
        wins = find_app_windows(False)
        if wins:
            for h in wins:
                try:
                    _u32.ShowWindow(h, SW_RESTORE)
                except Exception:
                    pass
            try:
                _u32.SetForegroundWindow(wins[0])
            except Exception:
                pass
            set_topmost(True)
            log("demo off")
        else:
            launch_window(mini=True)
        return
    STATE["demo"] = True
    if ipc:
        ipc.push("demo-on")
    hide_all_windows()
    log("demo on (all hidden)")


# ---------------------------------------------------------------- 开机自启
def autostart_cmdline():
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    return '"%s" "%s"' % (sys.executable, os.path.abspath(__file__))


def is_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, RUN_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(on):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_cmdline())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        log("autostart -> %s" % on)
        return True
    except Exception as exc:
        log("autostart failed: %s" % exc)
        msgbox("设置开机自启失败：%s" % exc, APP_NAME, 0x10)
        return False


def toggle_autostart():
    return set_autostart(not is_autostart())


# ---------------------------------------------------------------- 官网 / 版权 / 更新
def open_website():
    try:
        os.startfile(WEBSITE)
    except Exception as exc:
        log("open url failed: %s" % exc)
        msgbox("请在浏览器中访问：" + WEBSITE_TEXT, APP_NAME)


def show_copyright():
    msgbox(
        "%s · 待办事项  v%s\n\n"
        "%s\n"
        "%s\n\n"
        "官方网站：%s\n"
        "数据说明：全部数据仅保存在本机，不上传服务器。"
        % (APP_NAME, VERSION, COPYRIGHT_LINE, NON_COMMERCIAL, WEBSITE_TEXT),
        "版权说明",
    )


def _ver_tuple(s):
    out = []
    for part in str(s).split("."):
        try:
            out.append(int(part))
        except Exception:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def _fetch(url, limit=300000):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TodoApp/" + VERSION}
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return resp.read(limit).decode("utf-8", "ignore")


def _latest_version():
    """优先读取 version.json，读不到再退回官网首页正则匹配。"""
    try:
        data = json.loads(_fetch(VERSION_URL, 20000))
        if isinstance(data, dict):
            for key in ("version", "latest", "ver"):
                if data.get(key):
                    return _ver_tuple(data.get(key))
        elif isinstance(data, str):
            return _ver_tuple(data.strip())
    except Exception as exc:
        log("version.json unavailable: %s" % exc)
    html = _fetch(WEBSITE)
    found = re.findall(r"(?:版本(?:号)?[^\d]{0,6}|(?<![A-Za-z0-9])[vV])(\d+\.\d+(?:\.\d+)?)", html)
    best = (0, 0, 0)
    for f in found:
        t = _ver_tuple(f)
        if t > best:
            best = t
    return best if best > (0, 0, 0) else None


def check_update():
    def work():
        cur = _ver_tuple(VERSION)
        try:
            latest = _latest_version()
        except Exception as exc:
            log("update check failed: %s" % exc)
            msgbox(
                "检查更新失败：无法连接更新服务器。\n\n当前版本：v%s\n请稍后重试，或访问官网 %s 查看最新版本。"
                % (VERSION, WEBSITE_TEXT),
                "检查更新", 0x30,
            )
            return
        if latest and latest > cur:
            newv = ".".join(str(x) for x in latest)
            r = msgbox(
                "发现新版本 v%s（当前版本 v%s）\n\n是否打开官网下载更新？\n%s" % (newv, VERSION, WEBSITE_TEXT),
                "检查更新", 0x24,
            )
            if r == 6:  # IDYES
                open_website()
        elif latest:
            msgbox(
                "当前已是最新版本：v%s\n\n官方网站：%s" % (VERSION, WEBSITE_TEXT),
                "检查更新", 0x40,
            )
            log("update check: already latest (server v%s)" % ".".join(str(x) for x in latest))
        else:
            msgbox(
                "当前版本：v%s\n未在官网检测到版本信息，请访问官网 %s 查看是否有更新。"
                % (VERSION, WEBSITE_TEXT),
                "检查更新", 0x40,
            )
            log("update check: no version info on site")

    threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- 托盘
class Tray:
    def __init__(self, actions):
        self.actions = actions
        self.icon = None

    def refresh(self):
        try:
            if self.icon:
                self.icon.update_menu()
        except Exception as exc:
            log("menu refresh failed: %s" % exc)

    def build_menu(self, pystray):
        a = self.actions

        def demo_text(item):
            return "退出演示模式，恢复显示" if a["is_demo"]() else "演示模式，隐藏全部"

        def demo_checked(item):
            return bool(a["is_demo"]())

        def auto_checked(item):
            return bool(a["is_autostart"]())

        def opacity_menu():
            items = []
            for pct in (100, 90, 80, 70, 60, 50):
                items.append(pystray.MenuItem(
                    str(pct) + "%",
                    (lambda p=pct: a["set_opacity"](p / 100.0)),
                    checked=(lambda item, p=pct: abs(float(a["opacity_get"]()) - p / 100.0) < 0.005),
                    radio=True,
                ))
            return pystray.Menu(*items)

        return pystray.Menu(
            pystray.MenuItem("新建便签", lambda: a["new"]()),
            pystray.MenuItem("已完成记录", lambda: a["completed"]()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(demo_text, lambda: a["demo"](), checked=demo_checked),
            pystray.MenuItem("开机自启", lambda: a["autostart"](), checked=auto_checked),
            pystray.MenuItem("窗口透明度", opacity_menu()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("显示 / 置前窗口", lambda: a["show"](), default=True),
            pystray.MenuItem("重新打开紧急面板", lambda: a["mini"]()),
            pystray.MenuItem("窗口置顶", lambda: a["pin"]()),
            pystray.MenuItem("取消置顶", lambda: a["unpin"]()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出" + APP_SHORT, lambda: a["quit"]()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("访问官网 " + WEBSITE_TEXT, lambda: open_website()),
            pystray.MenuItem("版权说明", lambda: show_copyright()),
            pystray.MenuItem("检查更新", lambda: a["update"]()),
        )

    def start(self):
        import pystray
        from PIL import Image

        try:
            img = Image.open(TRAY_PATH).convert("RGBA")
        except Exception as exc:
            log("tray image fallback: %s" % exc)
            img = Image.new("RGBA", (64, 64), (0, 120, 212, 255))

        menu = self.build_menu(pystray)
        self.icon = pystray.Icon("todo_app", img, APP_NAME + " · 待办事项", menu)
        log("tray starting")
        self.icon.run()  # 主线程阻塞在这里，保证外壳常驻、图标常显


# ---------------------------------------------------------------- 主程序
def main():
    if not acquire_single_instance():
        log("already running, exit")
        wake_window()
        msgbox("「%s」已在运行，无需重复打开。" % APP_NAME, APP_NAME)
        return 0

    migrate_legacy_data_dir()
    os.makedirs(DATA_DIR, exist_ok=True)
    log("=== start === version=%s frozen=%s res=%s" % (VERSION, getattr(sys, "frozen", False), RES_DIR))
    saved_op = load_opacity_setting()
    if saved_op is not None:
        STATE["opacity"] = saved_op
        STATE["opacity_locked"] = True
        log("opacity restored: %.2f" % saved_op)
    if not os.path.exists(HTML_PATH):
        msgbox("缺少主程序文件 todo-app.html。", APP_NAME, 0x10)
        return 1

    ipc = IPC()
    ipc.start()
    STATE["ipc"] = ipc

    tray_ref = {"tray": None}

    def on_show():
        wake_window()

    def on_mini():
        if STATE["demo"]:
            wake_window()
            ipc.push("mini")
            return
        if not any_visible_window():
            if time.time() - STATE["last_launch"] > 2:
                launch_window(mini=True)
        else:
            ipc.push("mini")

    def on_pin():
        set_topmost(True)

    def on_unpin():
        set_topmost(False)

    def on_quit():
        close_app_windows()
        ipc.stop()
        try:
            if tray_ref["tray"] and tray_ref["tray"].icon:
                tray_ref["tray"].icon.stop()
        except Exception:
            pass
        threading.Timer(0.4, lambda: os._exit(0)).start()

    def on_demo():
        cmd_demo_toggle()
        if tray_ref["tray"]:
            tray_ref["tray"].refresh()

    def on_autostart():
        toggle_autostart()
        if tray_ref["tray"]:
            tray_ref["tray"].refresh()

    actions = {
        "new": cmd_new_note,
        "completed": cmd_completed,
        "demo": on_demo,
        "is_demo": lambda: STATE["demo"],
        "autostart": on_autostart,
        "is_autostart": is_autostart,
        "show": on_show,
        "mini": on_mini,
        "pin": on_pin,
        "unpin": on_unpin,
        "set_opacity": set_opacity_value,
        "opacity_get": lambda: STATE["opacity"],
        "quit": on_quit,
        "update": check_update,
    }
    tray = Tray(actions)
    tray_ref["tray"] = tray

    # 托盘消息循环放主线程（pystray/Win32 要求），窗口由子线程稍后拉起
    def boot():
        time.sleep(0.8)
        if not find_app_windows(False):
            launch_window(mini=True)
        time.sleep(2.2)
        set_topmost(True)
        apply_opacity()
        # 自检入口：仅当环境变量 TODO_TEST_CMD 有值时按序触发托盘动作（正常使用不会生效）
        test = os.environ.get("TODO_TEST_CMD", "").strip()
        if test:
            runners = {
                "new": cmd_new_note, "completed": cmd_completed,
                "demo": cmd_demo_toggle, "show": wake_window,
                "mini": lambda: ipc.push("mini"), "full": lambda: ipc.push("full"),
            }
            time.sleep(3.0)
            for name in [x.strip() for x in test.split(",") if x.strip()]:
                fn = runners.get(name)
                if fn:
                    log("test cmd: %s" % name)
                    try:
                        fn()
                    except Exception as exc:
                        log("test cmd failed: %s" % exc)
                elif name.startswith("opacity:"):
                    log("test cmd: %s" % name)
                    try:
                        set_opacity_value(name.split(":", 1)[1])
                    except Exception as exc:
                        log("test opacity failed: %s" % exc)
                time.sleep(3.0)
            log("test cmds done")

    threading.Thread(target=boot, daemon=True).start()
    log("shell ready")
    try:
        tray.start()
    except Exception as exc:
        log("tray loop failed: %s" % exc)
        msgbox("托盘启动失败：%s" % exc, APP_NAME, 0x10)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
