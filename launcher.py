from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765/"


def server_ready() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}api/status", timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def start_server() -> None:
    log_path = ROOT / "runtime" / "server.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    creation_flags = 0
    if os.name == "nt":
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    with log_path.open("a", encoding="utf-8") as log:
        subprocess.Popen(
            [sys.executable, str(ROOT / "run_workbench.py")],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
            close_fds=True,
        )


def main() -> int:
    if not server_ready():
        start_server()
    for _ in range(20):
        if server_ready():
            webbrowser.open(URL)
            return 0
        time.sleep(0.5)
    message = (
        "本地服务未能启动。请打开 runtime\\server.log 查看错误，"
        "并确认 Python 依赖已安装。"
    )
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "股票投资评估天团", 0x10)
    else:
        print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

