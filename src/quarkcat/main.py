# -*- coding: utf-8 -*-
"""应用入口：单实例、首次安装引导、aria2 引擎、浏览器应用窗口、后台常驻/卸载"""
import base64
import ctypes
import ctypes.wintypes
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import winreg

from quarkcat import APP_DESC, APP_ID, APP_NAME, VERSION
from quarkcat import paths
from quarkcat.aria import Aria, monitor_loop
from quarkcat.server import WebApp

NOWINDOW = 0x08000000
DETACHED = 0x00000008 | 0x00000200 | 0x08000000
IDLE_EXIT = 80
FIRST_WAIT = 180
_MUTEX = [None]
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


# ---------------------------------------------------------------- 单实例
def acquire_mutex():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    name = "Local\\" + APP_ID
    if os.environ.get("QUARKDL_INSTANCE"):
        name += "_" + os.environ["QUARKDL_INSTANCE"]
    h = k.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    _MUTEX[0] = h
    return err != 183          # 183 = ERROR_ALREADY_EXISTS


def release_mutex():
    if _MUTEX[0]:
        try:
            ctypes.windll.kernel32.CloseHandle(_MUTEX[0])
        except Exception:
            pass
        _MUTEX[0] = None


# ---------------------------------------------------------------- 窗口/提示
def msgbox(text, title, yesno=False, icon=0x40):
    flags = icon | 0x10000                 # MB_SETFOREGROUND
    if yesno:
        flags |= 0x4                       # MB_YESNO -> 6 是 / 7 否
    return int(ctypes.windll.user32.MessageBoxW(None, text, title, flags))


def open_window(url):
    for b in BROWSERS:
        if os.path.exists(b):
            try:
                subprocess.Popen([b, "--app=" + url, "--window-size=1000,760",
                                  "--no-first-run", "--no-default-browser-check"],
                                 close_fds=True)
                return True
            except Exception:
                pass
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def ping(port, timeout=1.5):
    try:
        with _OPENER.open("http://127.0.0.1:%d/api/ping" % port, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


# ---------------------------------------------------------------- 安装/卸载
def _pids_of_exe(path):
    """枚举指定可执行文件路径的进程 PID（不含当前进程）"""
    try:
        class PE32(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.wintypes.DWORD), ("cntUsage", ctypes.wintypes.DWORD),
                ("th32ProcessID", ctypes.wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.wintypes.DWORD), ("cntThreads", ctypes.wintypes.DWORD),
                ("th32ParentProcessID", ctypes.wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260),
            ]
        k = ctypes.windll.kernel32
        snap = k.CreateToolhelp32Snapshot(0x2, 0)
        if snap in (0, -1, 0xFFFFFFFF):
            return []
        target = os.path.normcase(os.path.abspath(path))
        out = []
        try:
            e = PE32()
            e.dwSize = ctypes.sizeof(PE32)
            more = k.Process32FirstW(snap, ctypes.byref(e))
            while more:
                if int(e.th32ProcessID) != os.getpid():
                    h = k.OpenProcess(0x1000, False, e.th32ProcessID)
                    if h:
                        try:
                            buf = ctypes.create_unicode_buffer(1024)
                            n = ctypes.wintypes.DWORD(1024)
                            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                                if os.path.normcase(buf.value) == target:
                                    out.append(int(e.th32ProcessID))
                        finally:
                            k.CloseHandle(h)
                more = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(snap)
        return out
    except Exception:
        return []


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def install_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", APP_ID)


def install_exe():
    return os.path.join(install_dir(), APP_ID + ".exe")


def running_installed():
    return is_frozen() and os.path.normcase(os.path.abspath(sys.executable)) == \
        os.path.normcase(os.path.abspath(install_exe()))


def desktop_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            v, _ = winreg.QueryValueEx(k, "Desktop")
        return os.path.expandvars(v)
    except Exception:
        return os.path.join(os.path.expanduser("~"), "Desktop")


def startmenu_dir():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                        r"Microsoft\Windows\Start Menu\Programs")


def shortcut_paths():
    name = APP_NAME + ".lnk"
    return [os.path.join(desktop_dir(), name), os.path.join(startmenu_dir(), name)]


def make_shortcut(lnk, target, desc):
    try:
        os.makedirs(os.path.dirname(lnk), exist_ok=True)
    except Exception:
        pass
    script = (
        "$ws = New-Object -ComObject WScript.Shell\n"
        "$s = $ws.CreateShortcut('%s')\n"
        "$s.TargetPath = '%s'\n"
        "$s.WorkingDirectory = '%s'\n"
        "$s.IconLocation = '%s,0'\n"
        "$s.Description = '%s'\n"
        "$s.Save()\n"
    ) % (lnk.replace("'", "''"), target.replace("'", "''"), os.path.dirname(target).replace("'", "''"),
         target.replace("'", "''"), desc.replace("'", "''"))
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                       capture_output=True, creationflags=NOWINDOW, timeout=40)
    if r.returncode != 0:
        raise RuntimeError("shortcut rc=%s %s" % (r.returncode, (r.stderr or b"").decode("utf-8", "replace")[:200]))


def set_run_key(exe):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, '"%s" --hidden' % exe)


def remove_run_key():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, APP_ID)
    except Exception:
        pass


def do_install():
    if not is_frozen():
        msgbox("安装/卸载仅支持打包后的 %s.exe。" % APP_ID, APP_NAME)
        return False
    target = install_exe()
    try:
        os.makedirs(install_dir(), exist_ok=True)
        cur = os.path.abspath(sys.executable)
        if os.path.normcase(cur) != os.path.normcase(target):
            tmp = target + ".new"
            shutil.copy2(cur, tmp)
            try:
                os.replace(tmp, target)
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                msgbox("写入程序文件失败：旧版本可能仍在运行。\n请先结束 %s.exe 再重试。" % APP_ID, APP_NAME, icon=0x30)
                return False
        try:
            for lnk in shortcut_paths():
                make_shortcut(lnk, target, APP_DESC)
            paths.log("shortcuts ok: %s" % shortcut_paths())
        except Exception as e:
            paths.log("shortcut FAIL %r" % e)
        set_run_key(target)
        paths.log("runkey ok; installed to %s" % target)
        return True
    except Exception as e:
        paths.log("install FAIL %r" % e)
        msgbox("安装失败：%s" % e, APP_NAME, icon=0x30)
        return False


def launch_installed(cfg):
    """释放互斥体后启动已安装副本（后台常驻），再打开窗口"""
    release_mutex()
    port = int(cfg["port"])
    subprocess.Popen([install_exe(), "--hidden"], close_fds=True,
                     creationflags=DETACHED, cwd=install_dir())
    for _ in range(20):
        time.sleep(0.5)
        if ping(port):
            break
    if "--hidden" not in sys.argv[1:]:
        open_window("http://127.0.0.1:%d/" % port)


def do_uninstall(cfg, silent=False):
    if not is_frozen():
        msgbox("安装/卸载仅支持打包后的 %s.exe。" % APP_ID, APP_NAME)
        return
    if not silent:
        ans = msgbox(
            "卸载「%s」将：\n\n"
            "· 停止后台下载服务（未完成的任务会暂停，已下载的文件保留）\n"
            "· 删除桌面/开始菜单快捷方式与开机自启\n"
            "· 删除程序文件\n\n"
            "下载目录与任务记录不会删除。确定卸载吗？" % APP_NAME,
            APP_NAME + " 卸载", yesno=True, icon=0x30)
        if ans != 6:
            return
    try:
        a = Aria(cfg)
        try:
            a.rpc("aria2.saveSession", [], timeout=8)
        except Exception:
            pass
        try:
            a.rpc("aria2.forceShutdown", [], timeout=8)
        except Exception:
            pass
        for _ in range(5):          # 等 aria2 自行退出；未退出则清理
            time.sleep(0.5)
            if not a.ok(timeout=2):
                break
        else:
            a.kill_all()
    except Exception as e:
        paths.log("uninstall aria FAIL %r" % e)
    remove_run_key()
    for lnk in shortcut_paths():
        try:
            os.remove(lnk)
        except OSError:
            pass
    target = install_exe()
    cur = os.path.abspath(sys.executable)
    # 结束后台常驻副本（否则程序文件被占用无法删除）
    for pid in _pids_of_exe(target):
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=NOWINDOW, timeout=10)
        except Exception:
            pass
    paths.log("uninstall: aria stopped, shortcuts/runkey removed")
    if os.path.normcase(cur) == os.path.normcase(target):
        # Popen 字符串形式直接交给 CreateProcess，避免列表形式二次加引号破坏内部引号
        cmd_line = 'cmd.exe /c ping -n 3 127.0.0.1 >nul & del /f /q "%s" & rmdir "%s"' % (
            target, install_dir())
        subprocess.Popen(cmd_line, creationflags=DETACHED, close_fds=True)
    else:
        try:
            os.remove(target)
            os.rmdir(install_dir())
        except OSError:
            pass
    paths.log("uninstall done")
    if not silent:
        msgbox("已卸载。\n下载目录与任务记录保留在：\n%s" % paths.data_dir(), APP_NAME)


# ---------------------------------------------------------------- 入口
def main():
    args = sys.argv[1:]
    if "--version" in args:
        return
    cfg = paths.load_config()
    if "--uninstall" in args:
        do_uninstall(cfg, silent="--yes" in args)
        return
    if "--install" in args:
        if do_install():
            launch_installed(cfg)
        return

    installed = running_installed()
    if is_frozen() and not installed and not ({"--portable", "--hidden", "--no-browser"} & set(args)) \
            and not cfg.get("install_asked"):
        ans = msgbox(
            "是否将「%s」安装到本机？\n\n"
            "· 复制到用户程序目录（无需管理员权限）\n"
            "· 创建桌面与开始菜单快捷方式\n"
            "· 开机自动后台运行，断点续传不中断\n"
            "· 之后可运行 %s.exe --uninstall 卸载\n\n"
            "选「是」安装并启动；选「否」以绿色版直接运行（不写快捷方式，不设开机自启）。"
            % (APP_NAME, APP_ID), APP_NAME, yesno=True)
        if ans == 6:
            if do_install():
                launch_installed(cfg)
            return
        cfg["install_asked"] = True
        paths.save_config(cfg)

    port = int(cfg["port"])
    url = "http://127.0.0.1:%d/" % port
    if not acquire_mutex():
        if "--hidden" not in args:
            open_window(url)
        return

    aria = Aria(cfg)
    aria.boot()
    app = WebApp(cfg, aria)
    try:
        app.start()
    except OSError as e:
        paths.log("server bind FAIL port=%d %r" % (port, e))
        release_mutex()
        if "--hidden" not in args:
            if ping(port):
                open_window(url)
            else:
                msgbox("启动失败：本机端口 %d 被占用，请修改 %s 中的 port 后重试。"
                       % (port, paths.config_path()), APP_NAME, icon=0x30)
        return

    threading.Thread(target=monitor_loop, args=(aria, app.stop_evt), daemon=True).start()
    if "--hidden" not in args and "--no-browser" not in args:
        open_window(url)
    paths.log("started port=%d installed=%s args=%s" % (port, installed, args))

    resident = ("--hidden" in args) or installed
    started = time.time()
    while True:
        time.sleep(2)
        if resident:
            continue
        now = time.time()
        lr = app.last_req
        if lr and now - lr > IDLE_EXIT:
            break
        if not lr and now - started > FIRST_WAIT:
            break
    paths.log("exit")
    try:
        aria.rpc("aria2.saveSession", [], timeout=8)
    except Exception:
        pass
    app.stop()
    release_mutex()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        paths.log("fatal:\n" + traceback.format_exc())
        raise
