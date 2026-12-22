# -*- coding: utf-8 -*-
"""路径与配置：资源目录（打包解包）、用户数据目录、config.json、日志"""
import json
import os
import sys
import time

from quarkcat import APP_ID


def app_root():
    """源码运行时为项目根目录（含 assets/），打包后为 PyInstaller 解包目录"""
    if getattr(sys, "_MEIPASS", None):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resource(name):
    return os.path.join(app_root(), "assets", name)


def data_dir():
    base = os.environ.get("QUARKDL_HOME") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_ID)
    os.makedirs(base, exist_ok=True)
    return base


def default_download_dir():
    return os.path.join(os.path.expanduser("~"), "Downloads", APP_ID)


def config_path():
    return os.path.join(data_dir(), "config.json")


def load_config():
    cfg = {"port": 8791, "aria_port": 6800, "download_dir": default_download_dir()}
    p = config_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            cfg.update(json.load(f) or {})
    except Exception:
        pass
    if os.environ.get("QUARKDL_PORT"):
        cfg["port"] = int(os.environ["QUARKDL_PORT"])
    if os.environ.get("QUARKDL_ARIA_PORT"):
        cfg["aria_port"] = int(os.environ["QUARKDL_ARIA_PORT"])
    if os.environ.get("QUARKDL_DOWNLOAD_DIR"):
        cfg["download_dir"] = os.environ["QUARKDL_DOWNLOAD_DIR"]
    try:
        os.makedirs(cfg["download_dir"], exist_ok=True)
    except Exception:
        pass
    if not os.path.exists(p):
        save_config(cfg)
    return cfg


def save_config(cfg):
    try:
        p = config_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except Exception:
        pass


def log(msg):
    try:
        p = os.path.join(data_dir(), "app.log")
        if os.path.exists(p) and os.path.getsize(p) > 2 * 1024 * 1024:
            os.replace(p, p + ".old")
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass
