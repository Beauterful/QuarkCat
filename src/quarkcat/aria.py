# -*- coding: utf-8 -*-
"""aria2 引擎：启动/守护、任务记录(tasks.json)与断点续传、过期直链刷新"""
import ctypes
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from ctypes import wintypes as wt

from quarkcat import ARIA_UA, paths
from quarkcat import quark

NOWINDOW = 0x08000000
DETACHED = 0x00000008 | 0x00000200 | 0x08000000
GRACE_SEC = 150


def log(msg):
    paths.log("aria: " + msg)


class Aria:
    def __init__(self, cfg):
        self.cfg = cfg
        self.port = int(cfg.get("aria_port") or 6800)
        self.rpc_url = "http://127.0.0.1:%d/jsonrpc" % self.port
        self.download_dir = cfg["download_dir"]
        data = paths.data_dir()
        self.bin_dir = os.path.join(data, "bin")
        self.exe = os.path.join(self.bin_dir, "aria2c.exe")
        self.conf = os.path.join(data, "aria2.conf")
        self.session = os.path.join(data, "session")
        self.tasks_path = os.path.join(data, "tasks.json")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.lock = threading.RLock()
        self._ensure_bin()
        self._write_conf()

    # ------------------------------------------------------------------ 初始化
    def _ensure_bin(self):
        src = paths.resource("aria2c.exe")
        try:
            if os.path.exists(self.exe) and os.path.getsize(self.exe) == os.path.getsize(src):
                return
        except OSError:
            pass
        os.makedirs(self.bin_dir, exist_ok=True)
        tmp = self.exe + ".new"
        shutil.copy2(src, tmp)
        os.replace(tmp, self.exe)

    @staticmethod
    def _p(p):
        return os.path.abspath(p).replace("\\", "/")

    def _write_conf(self):
        lines = [
            "dir=" + self._p(self.download_dir),
            "enable-rpc=true",
            "rpc-listen-port=%d" % self.port,
            "rpc-listen-all=false",
            "rpc-allow-origin-all=true",
            "continue=true",
            "auto-file-renaming=false",
            "allow-overwrite=false",
            "max-connection-per-server=16",
            "split=16",
            "max-concurrent-downloads=1",
            "min-split-size=1M",
            "file-allocation=none",
            "disk-cache=128M",
            "console-log-level=warn",
            "summary-interval=30",
            "log-level=notice",
            "log=" + self._p(os.path.join(paths.data_dir(), "aria2.log")),
            "save-session=" + self._p(self.session),
            "save-session-interval=10",
            "auto-save-interval=10",
        ]
        with open(self.conf, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    # ------------------------------------------------------------------ RPC
    def rpc(self, method, params=None, timeout=20.0):
        payload = json.dumps({"jsonrpc": "2.0", "id": "qdl", "method": method,
                              "params": params or []}).encode("utf-8")
        req = urllib.request.Request(self.rpc_url, data=payload,
                                     headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        if isinstance(data, dict) and data.get("error"):
            err = data["error"]
            raise RuntimeError(err.get("message") if isinstance(err, dict) else str(err))
        return data.get("result")

    def ok(self, timeout=5.0):
        try:
            self.rpc("aria2.getVersion", [], timeout=timeout)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ 进程
    def _aria_pids(self):
        """仅查找本应用自带的 aria2c 进程（按可执行文件路径匹配）"""
        try:
            class PE32(ctypes.Structure):
                _fields_ = [
                    ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD),
                    ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260),
                ]
            k = ctypes.windll.kernel32
            snap = k.CreateToolhelp32Snapshot(0x2, 0)
            if snap in (0, -1, 0xFFFFFFFF):
                return []
            target = os.path.normcase(os.path.abspath(self.exe))
            out = []
            try:
                e = PE32()
                e.dwSize = ctypes.sizeof(PE32)
                more = k.Process32FirstW(snap, ctypes.byref(e))
                while more:
                    if e.szExeFile.lower() == "aria2c.exe":
                        h = k.OpenProcess(0x1000, False, e.th32ProcessID)
                        if h:
                            try:
                                buf = ctypes.create_unicode_buffer(1024)
                                n = wt.DWORD(1024)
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

    def kill_all(self):
        """结束本应用的 aria2c 并等待彻底退出（含僵尸进程）"""
        for _ in range(6):
            pids = self._aria_pids()
            if not pids:
                return True
            for pid in pids:
                try:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=NOWINDOW, timeout=10)
                except Exception:
                    pass
            time.sleep(1.2)
        return not self._aria_pids()

    def start(self):
        args = [self.exe, "--conf-path=" + self.conf]
        try:
            if os.path.exists(self.session) and os.path.getsize(self.session) > 0:
                args.append("--input-file=" + self.session)
        except OSError:
            pass
        subprocess.Popen(args, creationflags=DETACHED, close_fds=True, cwd=self.bin_dir)
        for _ in range(60):
            time.sleep(0.5)
            if self.ok(timeout=5):
                return True
        return False

    def boot(self):
        """启动时确保 aria2 可用：已有健康实例则复用，否则清理残留后启动"""
        if self.ok(timeout=4):
            return True
        if self._aria_pids():
            self.kill_all()
        return self.start()

    # ------------------------------------------------------------------ 任务记录
    def load_tasks(self):
        with self.lock:
            try:
                with open(self.tasks_path, "r", encoding="utf-8") as f:
                    return list(json.load(f).get("tasks") or [])
            except Exception:
                return []

    def save_tasks(self, tasks):
        with self.lock:
            try:
                tmp = self.tasks_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"tasks": tasks}, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.tasks_path)
            except Exception as e:
                log("save_tasks FAIL %r" % e)

    def upsert_task(self, rec):
        with self.lock:
            tasks = self.load_tasks()
            tasks = [t for t in tasks if not (t.get("pwd_id") == rec.get("pwd_id")
                                              and t.get("fid") == rec.get("fid")
                                              and t.get("out") == rec.get("out"))]
            tasks.append(rec)
            self.save_tasks(tasks)

    # ------------------------------------------------------------------ 队列
    def add_uri(self, uri, out, dir_=None, pwd_id="", fid=""):
        opts = {"dir": dir_ or self.download_dir, "out": out,
                "header": ["User-Agent: " + ARIA_UA]}
        gid = self.rpc("aria2.addUri", [[uri], opts], timeout=25)
        if pwd_id and fid:
            self.upsert_task({"uri": uri, "dir": dir_ or self.download_dir, "out": out,
                              "pwd_id": pwd_id, "fid": fid})
        try:
            self.rpc("aria2.saveSession", [], timeout=15)
        except Exception:
            pass
        return gid

    def queue_names(self):
        names = set()
        try:
            for method, params in (("aria2.tellActive", [["files"]]),
                                   ("aria2.tellWaiting", [0, 100, ["files"]])):
                for t in self.rpc(method, params, timeout=15) or []:
                    for f in t.get("files", []):
                        names.add(os.path.basename(f.get("path", "").replace("\\", "/")))
        except Exception:
            pass
        return names

    def resolve_refresh(self, t):
        """按 pwd_id + fid 重新解析直链（旧直链过期/失效时）"""
        pwd_id, fid = t.get("pwd_id"), t.get("fid")
        if not (pwd_id and fid):
            return None
        try:
            stoken, files = quark.list_files(pwd_id, "")
            tok = next((f["token"] for f in files if f["fid"] == fid), "")
            url = quark.download_url(pwd_id, stoken, fid, tok)
            log("link refreshed %s" % t["out"][:40])
            return url
        except Exception as e:
            log("refresh FAIL %s %r" % (t["out"][:40], e))
            return None

    def restore_missing(self):
        """未完成（仍有 .aria2 控制文件）且不在队列里的任务刷新直链后重新入队"""
        tasks = self.load_tasks()
        if not tasks:
            return 0
        names = self.queue_names()
        alive, added, dirty = [], 0, False
        for t in tasks:
            if not (t.get("uri") and t.get("out") and t.get("dir")):
                continue
            out = t["out"]
            if out in names:
                alive.append(t)
                continue
            ctrl = os.path.join(t["dir"], out + ".aria2")
            if not os.path.exists(ctrl):
                dirty = True          # 已完成或已被移除
                continue
            fresh = self.resolve_refresh(t)
            if fresh:
                if fresh != t.get("uri"):
                    t["uri"] = fresh
                    dirty = True
                try:
                    self.add_uri(t["uri"], out, t["dir"], t.get("pwd_id", ""), t.get("fid", ""))
                    log("task restored %s" % out[:40])
                    added += 1
                except Exception as e:
                    log("task restore FAIL %s %r" % (out[:40], e))
            alive.append(t)
        if dirty or len(alive) != len(tasks):
            self.save_tasks(alive)
        return added


def monitor_loop(aria, stop_evt=None):
    """后台守护线程：RPC 判活（进程在则宽限 150s）、失联重启、定时补齐任务"""
    stop_evt = stop_evt or threading.Event()
    fail_since = 0.0
    last_restore = 0.0
    while not stop_evt.is_set():
        if aria.ok(timeout=15):
            fail_since = 0.0
            if time.time() - last_restore > 20:
                last_restore = time.time()
                try:
                    aria.restore_missing()
                except Exception as e:
                    log("restore_missing FAIL %r" % e)
        else:
            now = time.time()
            if not fail_since:
                fail_since = now
            failing = now - fail_since
            pids = aria._aria_pids()
            if pids and failing < GRACE_SEC:
                log("aria2 RPC slow (%.0fs, proc alive) -> wait" % failing)
            else:
                log("aria2 RPC unresponsive %.0fs (procs=%s) -> restart" % (failing, bool(pids)))
                if not aria.kill_all():
                    log("kill incomplete: aria2c still exists, skip restart")
                else:
                    fail_since = 0.0
                    ok = aria.start()
                    log("aria2 restarted (rpc_ok=%s)" % ok)
                    if ok:
                        try:
                            aria.restore_missing()
                        except Exception as e:
                            log("restore after restart FAIL %r" % e)
                            continue
        stop_evt.wait(8)
