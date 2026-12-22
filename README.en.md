# QuarkCat (夸克猫下载)

[简体中文](README.md) | **English**

A small Windows desktop tool that turns Quark Pan (夸克网盘) share links into **paste link → download automatically → watch progress in a graphical window**. It ships as a single `.exe`, requires **no browser extension and no Tampermonkey userscript**, and bundles an aria2 serial queue with a multi-task progress dashboard.

> No Python installation and no administrator rights needed — double-click to install, or run it as a portable app.

![QuarkCat window](docs/screenshot.png)

## Features

- **Paste a link and go**: click **Add Link** at the top right → paste a Quark share link or a whole share message (the passcode is detected automatically) → parse the file list → tick the files you want and start downloading. You can also press `Ctrl+V` on any empty area of the window to read a share link straight from the clipboard.
- **Built-in aria2 engine**: aria2c is bundled, with multi-connection downloads and resume support. **Only one task downloads at a time**; the rest wait in the queue, so tasks never fight over bandwidth.
- **Sunset-coral progress window**: one card per task (progress, speed, downloaded/total, pause/resume, open folder). The bottom dashboard shows up to three tasks at once — a large ring for the main task on the left, and two secondary rows on the right (each with its own ring, filename, speed, time remaining and pause button).
- **Top application menu bar**: a cream-coloured menu bar (`Edit / Window / Help / About`) at the top of the window: paste a link from the clipboard, copy a progress summary, open the config file and logs, clear completed tasks, minimise/close the window, view system info and licence details.
- **Automatic recovery**: when a direct link expires or the app restarts, the link is re-resolved and the download resumes from where it stopped. A background watchdog restarts aria2 if it stops responding (with a 150-second grace period to avoid false kills).
- **One-click install/uninstall**: on first launch it asks whether to install locally; once installed it creates desktop/Start menu shortcuts and starts in the background at logon, without administrator rights.

## Requirements

- Windows 10 / 11 (64-bit)
- Microsoft Edge (preinstalled on Windows) or Google Chrome to render the app window; if neither is found, the default browser is used

## Download & Install

1. Download `QuarkCat.exe` (from Releases or the `dist` folder).
2. Double-click it. A dialog asks whether to install:
   - **Yes**: copies the app to `%LOCALAPPDATA%\Programs\QuarkCat\`, creates desktop/Start menu shortcuts and enables start-up in the background (writes `HKCU\...\Run`; no admin rights required).
   - **No**: runs as a portable app (no shortcuts, no auto-start).
3. After that, double-click **夸克猫下载** on the desktop to open the window.

Command-line options:

| Option | Description |
| --- | --- |
| `--install` | Install silently and launch |
| `--portable` | Force portable mode (don't ask to install) |
| `--hidden` | Background only (run the download engine), no window |
| `--uninstall` | Uninstall with a confirmation dialog; `--uninstall --yes` for silent uninstall |

## Usage

- **Add a link**: click **＋ 添加链接** at the top right, paste a link such as `https://pan.quark.cn/s/xxxxxxxx` or a whole share message (passcodes like `提取码：abcd` are recognised too), then click **解析链接**. The largest file (usually the main video) is ticked by default; tick subtitles or other files as needed and click **开始下载**. You can also press `Ctrl+V` on an empty area of the page to read the clipboard.
- **Download queue**: one task downloads at a time; the rest show "waiting" and start automatically when the current one finishes.
- **Bottom dashboard**: with one task only the main area is shown; with 2–3 tasks the secondary rows appear on the right, each with its own pause/resume button.
- **Top menu bar**: sits directly below the window title bar (cream background). Its four menus contain:

| Menu | Items |
| --- | --- |
| 编辑(E) — Edit | Paste and add link (Ctrl+V), copy progress summary, open config file, clear completed tasks, quit QuarkCat |
| 窗口(W) — Window | Minimise, reload UI (F5), open download folder, open parent folder, open data folder, view log, close window |
| 帮助(H) — Help | Help, keyboard shortcuts, FAQ, project home, check for updates, report an issue |
| 关于(A) — About | About QuarkCat, system info, open-source licence (GPL-3.0), third-party components (aria2) |

- **Open folder**: the folder button on each card jumps straight to the downloaded file.
- **Save location**: defaults to `%USERPROFILE%\Downloads\QuarkCat`. Edit `download_dir` in `%LOCALAPPDATA%\QuarkCat\config.json` to change it (any drive/folder works; restart the app to apply), or open the file from **Edit → Open config file**.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+V` | On an empty area (no dialog open, focus not in a text field): read the clipboard and parse a Quark share link if one is found |
| `Ctrl+Enter` | In the paste box: parse the link immediately |
| `Esc` | Close the open dropdown menu or dialog |
| `F5` | Reload the UI (downloads are not interrupted) |

## Data & logs

User data folder: `%LOCALAPPDATA%\QuarkCat\`

| File | Description |
| --- | --- |
| `config.json` | Download folder, window service port (default 8791), aria2 RPC port (default 6800) |
| `tasks.json` | Parsed records of unfinished tasks (used to refresh expired links and resume) |
| `session`, `aria2.conf`, `aria2.log` | aria2 session, runtime configuration and log |
| `bin\aria2c.exe` | Bundled aria2 engine, extracted on first run |
| `app.log` | Application log |

## Uninstall

- Run the installed `QuarkCat.exe --uninstall`, or run the program file behind the desktop/Start menu shortcut with `--uninstall`. After confirmation it stops the background service and removes shortcuts, auto-start and the program files.
- **Downloaded files, task records and configuration stay in the data folder** — they are never deleted automatically; remove them manually if you wish.

## Build from source

Requires Python 3.10+ (developed with 3.13) and PyInstaller (installed via pip):

```bash
pip install pyinstaller
python build.py
# output: dist/QuarkCat.exe
```

Project layout:

```
quarkcat/
├─ src/
│  ├─ entry.py               # PyInstaller entry point
│  └─ quarkcat/
│     ├─ __init__.py         # app name, version, user agent
│     ├─ paths.py            # resource/data folders, config.json, logging
│     ├─ quark.py            # Quark share parsing: stoken → file list → direct link
│     ├─ aria.py             # aria2 lifecycle & watchdog, queue, resume, link refresh
│     ├─ server.py           # local web server & API (state / actions / link parsing / menu actions)
│     └─ main.py             # single instance, install/uninstall, window, background mode
├─ assets/
│  ├─ index.html             # "Sunset coral" UI (top menu bar + multi-task dashboard)
│  ├─ app.ico / favicon.*    # orange cat cartoon icon
│  └─ aria2c.exe             # aria2 1.37.0 win-64bit (GPLv2, see below)
├─ docs/screenshot.png       # UI screenshot
├─ build.py                  # one-command build
├─ version_info.txt          # exe version info
└─ LICENSE                   # GPL-3.0
```

## FAQ

- **The window doesn't open / doesn't respond**: make sure Edge or Chrome is installed, and check whether port 8791 is already in use (change `port` in `config.json`).
- **A task shows 0 speed / waiting**: downloads are serial — a task starts only after the previous one finishes. The Quark direct link may also be temporarily unavailable; the app retries automatically.
- **Link parsing fails or asks for a passcode**: the share may have expired or been cancelled, or a correct passcode is required.
- **Slow downloads**: speed depends on the Quark account, file and time of day. QuarkCat already uses 16 parallel connections.
- **Want concurrent downloads again**: change `max-concurrent-downloads` in `aria2.conf` (not recommended: concurrent random writes to a mechanical HDD slow the RPC down and can even stall it — tested).

## Disclaimer & third-party components

- QuarkCat only calls the public endpoints needed to read share pages. It is **not affiliated with or endorsed by Quark**, and those endpoints may change at any time and break the app.
- Only download content you are allowed to save and use, and comply with applicable laws and the cloud drive's terms of service. You bear all responsibility for how you use this tool.
- The UI and parsing approach draw on publicly documented cloud-drive direct-link techniques, for learning and exchange only.
- **aria2** (`assets/aria2c.exe`, GPLv2): source at https://github.com/aria2/aria2 , full licence in `assets/aria2-COPYING.txt`.
- Packaged with [PyInstaller](https://pyinstaller.org/).

## Licence

This project's source code is licensed under the [GNU General Public License v3.0](LICENSE).
