# -*- coding: utf-8 -*-
"""一键打包：python build.py  ->  dist/QuarkCat.exe（单文件、无控制台窗口）"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "QuarkCat",
        "--icon", os.path.join(HERE, "assets", "app.ico"),
        "--paths", os.path.join(HERE, "src"),
        "--add-data", os.path.join(HERE, "assets") + ";assets",
        "--version-file", os.path.join(HERE, "version_info.txt"),
        "--exclude-module", "tkinter",
        "--distpath", os.path.join(HERE, "dist"),
        "--workpath", os.path.join(HERE, "build"),
        "--specpath", HERE,
        os.path.join(HERE, "src", "entry.py"),
    ]
    raise SystemExit(subprocess.call(args, cwd=HERE))


if __name__ == "__main__":
    main()
