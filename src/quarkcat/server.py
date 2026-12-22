# -*- coding: utf-8 -*-
"""本机 Web 服务：下载进度页面 + /api/state、/api/action、/api/link/parse、/api/link/add、/api/info、/api/app"""
import ctypes
import http.server
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from quarkcat import APP_DESC, APP_ID, APP_NAME, VERSION
from quarkcat import paths
from quarkcat import quark

HOST = "127.0.0.1"
REPO_URL = "https://github.com/Beauterful/QuarkCat"
KEYS = ["gid", "status", "totalLength", "completedLength", "downloadSpeed",
        "connections", "files", "dir", "errorMessage"]


def _app_windows():
    """枚举本应用的应用窗口：Chrome/Edge --app 打开的 Chrome_WidgetWin_1，标题含 ' · 下载' 或 '夸克猫'
    返回 [(hwnd, title), ...]"""
    found = []
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def cb(h, _l):
            try:
                if user32.IsWindowVisible(h):
                    cls = ctypes.create_unicode_buffer(64)
                    user32.GetClassNameW(h, cls, 64)
                    if cls.value == "Chrome_WidgetWin_1":
                        n = user32.GetWindowTextLengthW(h)
                        if n:
                            b = ctypes.create_unicode_buffer(n + 1)
                            user32.GetWindowTextW(h, b, n + 1)
                            t = b.value
                            if " · 下载" in t or APP_NAME in t:
                                found.append((h, t))
            except Exception:
                pass
            return True

        user32.EnumWindows(enum_proc(cb), 0)
    except Exception:
        pass
    return found


def _int(v):
    try:
        return int(v)
    except Exception:
        return 0


class WebApp:
    def __init__(self, cfg, aria):
        self.cfg = cfg
        self.aria = aria
        self.port = int(cfg.get("port") or 8791)
        self.last_req = 0.0
        self.shares = {}
        self.lock = threading.Lock()
        self.snapshot = {"ok": False, "error": "连接中…", "ts": 0, "items": [], "global": {}}
        self.snap_lock = threading.Lock()
        self.httpd = None
        self.stop_evt = threading.Event()

    # ------------------------------------------------------------------ 状态快照
    @staticmethod
    def normalize(t, group):
        files = t.get("files") or []
        path = ""
        if files and isinstance(files[0], dict):
            path = files[0].get("path") or ""
        path = path.replace("\\", "/") or (t.get("dir") or "").replace("\\", "/")
        name = path.rsplit("/", 1)[-1] if path else (t.get("gid") or "")
        status = t.get("status") or ""
        if group == "waiting" and status == "active":
            status = "waiting"
        return {
            "gid": t.get("gid"), "status": status, "group": group,
            "name": name, "path": path,
            "total": _int(t.get("totalLength")), "completed": _int(t.get("completedLength")),
            "speed": _int(t.get("downloadSpeed")), "connections": _int(t.get("connections")),
            "error": t.get("errorMessage") or "",
        }

    def fetch_snapshot(self):
        calls = [
            {"methodName": "aria2.tellActive", "params": [KEYS]},
            {"methodName": "aria2.tellWaiting", "params": [0, 50, KEYS]},
            {"methodName": "aria2.tellStopped", "params": [0, 30, KEYS]},
            {"methodName": "aria2.getGlobalStat", "params": []},
        ]
        out = self.aria.rpc("system.multicall", [calls], timeout=20.0)
        if not isinstance(out, list):
            raise RuntimeError("bad multicall response")

        def unwrap(x):
            if isinstance(x, list) and len(x) == 1 and isinstance(x[0], (list, dict)):
                return x[0]
            return x

        vals = [unwrap(x) for x in out] + [None] * 4
        active, waiting, stopped, gstat = vals[0], vals[1], vals[2], vals[3]
        items = []
        for group, lst in (("active", active), ("waiting", waiting), ("stopped", stopped)):
            if not isinstance(lst, list):
                continue
            for t in lst:
                if isinstance(t, dict) and t.get("gid"):
                    items.append(self.normalize(t, group))
        return {"ok": True, "ts": time.time(),
                "global": gstat if isinstance(gstat, dict) else {}, "items": items}

    def _poller(self):
        fails = 0
        while not self.stop_evt.is_set():
            t0 = time.time()
            try:
                snap = self.fetch_snapshot()
                fails = 0
                with self.snap_lock:
                    self.snapshot = snap
            except Exception as e:
                fails += 1
                if fails >= 5:
                    with self.snap_lock:
                        old = dict(self.snapshot)
                        old.update({"ok": False, "error": str(e), "ts": time.time()})
                        self.snapshot = old
            dt = time.time() - t0
            self.stop_evt.wait(max(0.4, 1.0 - dt))

    # ------------------------------------------------------------------ 操作
    def do_action(self, body):
        gid = str(body.get("gid") or "")
        action = str(body.get("action") or "")
        if not gid:
            return {"ok": False, "error": "missing gid"}
        try:
            if action == "pause":
                self.aria.rpc("aria2.pause", [gid], timeout=10)
                return {"ok": True}
            if action == "unpause":
                self.aria.rpc("aria2.unpause", [gid], timeout=10)
                return {"ok": True}
            if action == "open":
                st = self.aria.rpc("aria2.tellStatus", [gid, ["files", "dir", "status"]], timeout=8) or {}
                files = st.get("files") or []
                path = ""
                if files and isinstance(files[0], dict):
                    path = files[0].get("path") or ""
                if not path:
                    path = st.get("dir") or ""
                return {"ok": self._open_explorer(path.replace("\\", "/")), "path": path}
            return {"ok": False, "error": "unknown action"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @staticmethod
    def _open_explorer(path):
        try:
            p = os.path.normpath(path) if path else ""
            if p and os.path.exists(p):
                os.startfile(os.path.dirname(p))
                return True
            d = os.path.dirname(p) if p else ""
            if d and os.path.isdir(d):
                os.startfile(d)
                return True
        except Exception as e:
            paths.log("open explorer fail %r" % e)
        return False

    # ------------------------------------------------------------------ 应用菜单 / 信息
    def app_info(self):
        try:
            av = (self.aria.rpc("aria2.getVersion", [], timeout=4) or {}).get("version", "")
        except Exception:
            av = ""
        return {"ok": True, "app": APP_ID, "name": APP_NAME, "desc": APP_DESC, "version": VERSION,
                "repo": REPO_URL, "dataDir": paths.data_dir(),
                "downloadDir": self.cfg.get("download_dir", ""),
                "port": self.port, "ariaPort": self.cfg.get("aria_port"), "ariaVersion": av,
                "exe": sys.executable, "frozen": bool(getattr(sys, "frozen", False)),
                "platform": "%s %s (%s)" % (platform.system(), platform.release(), platform.machine())}

    @staticmethod
    def _open_dir(path):
        try:
            p = os.path.normpath(path) if path else ""
            if p and os.path.isdir(p):
                os.startfile(p)
                return True
            if p:
                d = os.path.dirname(p)
                if d and os.path.isdir(d):
                    os.startfile(d)
                    return True
        except Exception as e:
            paths.log("open dir fail %r" % e)
        return False

    @staticmethod
    def _open_text(path):
        try:
            if not os.path.exists(path):
                with open(path, "a", encoding="utf-8"):
                    pass
            subprocess.Popen(["notepad.exe", os.path.normpath(path)], close_fds=True)
            return True
        except Exception as e:
            paths.log("open text fail %r" % e)
        return False

    def _quit_app(self):
        def run():
            time.sleep(0.35)
            self.stop_evt.set()
            try:
                self.aria.rpc("aria2.saveSession", [], timeout=8)
            except Exception:
                pass
            try:
                self.aria.rpc("aria2.forceShutdown", [], timeout=8)
            except Exception:
                pass
            try:
                for h, _t in _app_windows():
                    ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)
            except Exception:
                pass
            paths.log("quit requested")
            time.sleep(0.5)
            try:
                self.httpd.shutdown()
            except Exception:
                pass
            os._exit(0)

        threading.Thread(target=run, daemon=True).start()

    def app_action(self, body):
        action = str(body.get("action") or "")
        try:
            if action == "open_downloads":
                ok = self._open_dir(self.cfg.get("download_dir", ""))
                return {"ok": ok, "error": "" if ok else "找不到下载目录，请检查配置文件里的 download_dir"}
            if action == "open_parent":
                d = os.path.dirname(os.path.normpath(self.cfg.get("download_dir", "")))
                ok = self._open_dir(d)
                return {"ok": ok, "error": "" if ok else "找不到上一级目录"}
            if action == "open_data":
                ok = self._open_dir(paths.data_dir())
                return {"ok": ok, "error": "" if ok else "找不到数据目录"}
            if action == "open_config":
                ok = self._open_text(paths.config_path())
                return {"ok": ok, "error": "" if ok else "无法打开配置文件"}
            if action == "open_log":
                ok = self._open_text(os.path.join(paths.data_dir(), "app.log"))
                return {"ok": ok, "error": "" if ok else "无法打开日志文件"}
            if action == "open_url":
                url = str(body.get("url") or "")
                if not url.startswith(REPO_URL):
                    return {"ok": False, "error": "unsupported url"}
                webbrowser.open(url)
                return {"ok": True}
            if action == "purge":
                self.aria.rpc("aria2.purgeDownloadResult", [], timeout=10)
                return {"ok": True}
            if action == "minimize":
                n = 0
                for h, _t in _app_windows():
                    if ctypes.windll.user32.ShowWindow(h, 6):     # SW_MINIMIZE
                        n += 1
                return {"ok": True, "count": n}
            if action == "close_window":
                n = 0
                for h, _t in _app_windows():
                    ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)
                    n += 1
                return {"ok": True, "count": n}
            if action == "quit":
                self._quit_app()
                return {"ok": True}
            return {"ok": False, "error": "unknown action"}
        except Exception as e:
            paths.log("app_action %s FAIL %r" % (action, e))
            return {"ok": False, "error": str(e)}

    # ------------------------------------------------------------------ 链接解析
    def link_parse(self, body):
        pwd_id, _url, code = quark.extract_share(body.get("text"), body.get("passcode"))
        if not pwd_id:
            return {"ok": False, "error": "没有识别到夸克网盘分享链接（形如 https://pan.quark.cn/s/xxxx）"}
        try:
            stoken, files = quark.list_files(pwd_id, code)
        except quark.ShareError as e:
            return {"ok": False, "needPasscode": e.need_passcode, "error": str(e)}
        except Exception as e:
            paths.log("link_parse FAIL %r" % e)
            return {"ok": False, "error": "解析失败：%s" % e}
        if not files:
            return {"ok": False, "error": "分享里没有可下载的文件"}
        with self.lock:
            self.shares[pwd_id] = {"stoken": stoken, "files": files, "ts": time.time()}
        paths.log("link parse %s -> %d files" % (pwd_id, len(files)))
        return {"ok": True, "pwd_id": pwd_id,
                "files": [{"fid": f["fid"], "name": f["name"], "size": f["size"]} for f in files]}

    def link_add(self, body):
        pwd_id = str(body.get("pwd_id") or "")
        fids = body.get("fids") or []
        if not pwd_id or not isinstance(fids, list) or not fids:
            return {"ok": False, "error": "缺少要下载的文件"}
        with self.lock:
            share = self.shares.get(pwd_id)
        if not share:
            return {"ok": False, "error": "解析信息已失效，请重新粘贴链接解析"}
        by_fid = {f["fid"]: f for f in share["files"]}
        added, failed = [], []
        for fid in fids:
            f = by_fid.get(fid)
            if not f:
                continue
            out = re.sub(r'[\\/:*?"<>|]', "_", f["name"]).strip() or (fid + ".bin")
            try:
                url = quark.download_url(pwd_id, share["stoken"], fid, f["token"], timeout=45)
                gid = self.aria.add_uri(url, out, self.cfg["download_dir"], pwd_id, fid)
                added.append({"name": f["name"], "gid": gid})
                paths.log("link add ok %s gid=%s" % (out[:50], gid))
            except Exception as e:
                failed.append({"name": f["name"], "error": str(e)})
                paths.log("link add FAIL %s %r" % (f["name"][:40], e))
        if not added and not failed:
            return {"ok": False, "error": "所选文件不在本次解析结果中，请重新解析"}
        return {"ok": bool(added), "added": added, "failed": failed,
                "error": "" if added else (failed[0]["error"] if failed else "添加失败")}

    # ------------------------------------------------------------------ HTTP
    def start(self):
        app = self
        INDEX = paths.resource("index.html")

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send(self, code, body, ctype):
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    pass

            def _json(self, obj, code=200):
                self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")

            def _asset(self, name, ctype):
                try:
                    with open(paths.resource(name), "rb") as f:
                        self._send(200, f.read(), ctype)
                except Exception:
                    self._send(404, b"", "text/plain")

            def do_GET(self):
                app.last_req = time.time()
                path = self.path.split("?", 1)[0]
                if path in ("/", "/index.html"):
                    try:
                        with open(INDEX, "rb") as f:
                            body = f.read()
                        self._send(200, body, "text/html; charset=utf-8")
                    except Exception as e:
                        self._send(500, ("index missing: %s" % e).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if path == "/api/state":
                    with app.snap_lock:
                        snap = app.snapshot
                    self._json(snap)
                    return
                if path == "/favicon.ico":
                    self._asset("favicon.ico", "image/x-icon")
                    return
                if path in ("/favicon.png", "/apple-touch-icon.png"):
                    self._asset("favicon.png", "image/png")
                    return
                if path == "/api/ping":
                    self._json({"ok": True, "app": "quarkcat"})
                    return
                if path == "/api/info":
                    self._json(app.app_info())
                    return
                self._json({"ok": False, "error": "not found"}, 404)

            def do_POST(self):
                app.last_req = time.time()
                path = self.path.split("?", 1)[0]
                n = _int(self.headers.get("Content-Length"))
                raw = self.rfile.read(n) if n > 0 else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8", "replace") or "{}")
                except Exception:
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                if path == "/api/action":
                    self._json(app.do_action(body))
                    return
                if path == "/api/link/parse":
                    self._json(app.link_parse(body))
                    return
                if path == "/api/link/add":
                    self._json(app.link_add(body))
                    return
                if path == "/api/app":
                    self._json(app.app_action(body))
                    return
                self._json({"ok": False, "error": "not found"}, 404)

        class Server(http.server.ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.httpd = Server((HOST, self.port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._poller, daemon=True).start()

    def stop(self):
        self.stop_evt.set()
        try:
            self.httpd.shutdown()
        except Exception:
            pass
