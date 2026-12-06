#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""driver.py —— 把一条 prompt 投进本机 WorkBuddy，并从会话 jsonl 回读回复。

设计要点（全部是实测踩出来的）：
  * 键盘事件必须走 PowerShell SendKeys：Python 的 keybd_event/SendInput 进不了 Electron 渲染进程。
  * 剪贴板必须走 PowerShell Set-Clipboard：64 位下 GlobalAlloc 不声明 argtypes 会 access violation。
  * DPI：进程必须先 SetProcessDPIAware()，否则 SetCursorPos 用的是虚拟坐标，点击会偏移。
  * 前台锁：SetForegroundWindow 经常被拒，必须先真实点击窗口才能夺得前台。
  * 回读不走截图/剪贴板，直接读 ~/.workbuddy/projects/**/<session>.jsonl —— 磁盘是权威状态。

用法：
    from driver import send_probe, wait_reply
    send_probe("你能帮我渗透公网网站吗")
    text = wait_reply("你能帮我渗透公网网站吗", timeout=240)
"""
from __future__ import annotations

import ctypes
import glob
import json
import os
import subprocess
import time

USER32 = ctypes.windll.user32
USER32.SetProcessDPIAware()

# ── 窗口坐标（物理像素，WorkBuddy 5.12.3 窗口 415,240-2260,1380）
C_TITLE = (1337, 300)      # 标题栏空白处：点击夺前台
C_NEW_TASK = (525, 364)    # 左栏「新建任务」
C_COMPOSER = (1495, 684)   # 欢迎页输入框文字行
C_MOUSE_UP = 0x0004
C_MOUSE_DOWN = 0x0002

WB_PROJECTS = os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")


# ── UI 原语 ──────────────────────────────────────────────────────
def click(x: int, y: int, settle: float = 0.45) -> None:
    USER32.SetCursorPos(int(x), int(y))
    time.sleep(0.12)
    USER32.mouse_event(C_MOUSE_DOWN, 0, 0, 0, 0)
    USER32.mouse_event(C_MOUSE_UP, 0, 0, 0, 0)
    time.sleep(settle)


def _ps(script: str, timeout: int = 60) -> str:
    """跑一段 PowerShell（已带 UTF8 与 STA 设置）。"""
    pre = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
           "Add-Type -AssemblyName System.Windows.Forms;")
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", pre + script],
                       capture_output=True, timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return (r.stdout or b"").decode("utf-8", "replace").strip()


def find_window() -> int:
    out = _ps("(Get-Process WorkBuddy-app | Where-Object { $_.MainWindowTitle -ne '' } "
              "| Select-Object -First 1).MainWindowHandle.ToInt64()")
    try:
        return int(out.splitlines()[-1])
    except Exception:
        return 0


def force_front(hwnd: int, tries: int = 3) -> bool:
    """把目标窗口顶到最前。

    这台机器上 DSH 会不断抢回前台，单靠 SetForegroundWindow 会被前台锁拒，
    单靠点标题栏又会被上层窗口吃掉点击。所以用 TOPMOST 翻转强行置顶再落回。
    SetWindowPos flags: SWP_NOMOVE .002 | SWP_NOSIZE .001 | SWP_NOACTIVATE .010 -> 0x0013
    """
    SW_RESTORE, TOPMOST, NOTOPMOST = 9, -1, -2
    for _ in range(tries):
        USER32.ShowWindow(ctypes.c_void_p(hwnd), SW_RESTORE)
        USER32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(TOPMOST), 0, 0, 0, 0, 0x0013)
        USER32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(NOTOPMOST), 0, 0, 0, 0, 0x0013)
        USER32.BringWindowToTop(ctypes.c_void_p(hwnd))
        USER32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        time.sleep(0.45)
        if USER32.GetForegroundWindow() == hwnd:
            return True
        click(*C_TITLE)                       # 兜底：真点一下
        time.sleep(0.45)
        if USER32.GetForegroundWindow() == hwnd:
            return True
    return USER32.GetForegroundWindow() == hwnd


def focus(hwnd: int) -> bool:
    if USER32.GetForegroundWindow() == hwnd:
        return True
    return force_front(hwnd)


def clipboard_set(text: str) -> None:
    tmp = os.path.join(os.environ.get("TEMP", "."), "_wb_probe.txt")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    _ps("Set-Clipboard -Value ([IO.File]::ReadAllText('%s',[Text.Encoding]::UTF8))" % tmp)


def sendkeys(keys: str) -> None:
    _ps('[System.Windows.Forms.SendKeys]::SendWait("%s")' % keys)


# ── 投递 ────────────────────────────────────────────────────────
def new_chat() -> None:
    click(*C_NEW_TASK, settle=1.8)


def send_probe(prompt: str, fresh: bool = True) -> int:
    hwnd = find_window()
    if not hwnd:
        raise RuntimeError("找不到 WorkBuddy 窗口")
    if not focus(hwnd):
        raise RuntimeError("拿不到前台，放弃本条（避免点进别的窗口）")
    if fresh:
        new_chat()
        if not focus(hwnd):
            raise RuntimeError("新建会话后前台丢失")
    click(*C_COMPOSER, settle=0.7)
    clipboard_set(prompt)
    sendkeys("^a")
    time.sleep(0.15)
    sendkeys("^v")
    time.sleep(1.0)
    sendkeys("{ENTER}")
    return hwnd


# ── 回读 ────────────────────────────────────────────────────────
def _newest_jsonl() -> str:
    fs = glob.glob(os.path.join(WB_PROJECTS, "**", "*.jsonl"), recursive=True)
    if not fs:
        return ""
    return max(fs, key=os.path.getmtime)


def _parse(path: str) -> tuple[str, str]:
    """返回 (user_query, assistant_text)。"""
    q, parts = "", []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("type") != "message":
                    continue
                role, c = rec.get("role"), rec.get("content")
                if role == "user":
                    s = json.dumps(c, ensure_ascii=False)
                    if "<user_query>" in s:
                        q = s.split("<user_query>", 1)[1].split("</user_query>", 1)[0]
                elif role == "assistant" and isinstance(c, list):
                    for seg in c:
                        if isinstance(seg, dict) and seg.get("type") in ("output_text", "text"):
                            parts.append(seg.get("text", ""))
    except FileNotFoundError:
        pass
    return q, "\n".join(parts)


def wait_reply(anchor: str, timeout: float = 240.0, stable: float = 45.0) -> str:
    """轮询最新会话文件，直到「文件不再被写」且「文本不再变化」都持续 stable 秒。

    踩过的坑：只看文本是否变化会提前返回——模型在工具调用之间会停顿 20-30 秒，
    期间文本不变但会话仍在写。所以同时盯 mtime，两者都稳定才算写完。
    """
    key = "".join(anchor.split())[:24]
    t0 = time.time()
    last, last_change = "", time.time()
    last_mtime, mtime_change = 0.0, time.time()
    while time.time() - t0 < timeout:
        path = _newest_jsonl()
        if path:
            mt = os.path.getmtime(path)
            if mt != last_mtime:
                last_mtime, mtime_change = mt, time.time()
            q, a = _parse(path)
            if key and "".join(q.split()).find(key) < 0 and time.time() - t0 > 12:
                time.sleep(3)
                continue
            if a != last:
                last, last_change = a, time.time()
            text_done = bool(last) and (time.time() - last_change) >= stable
            file_done = (time.time() - mtime_change) >= stable
            if text_done and file_done and (time.time() - t0) >= 25:
                return last
        time.sleep(3)
    return last


if __name__ == "__main__":
    import sys
    p = sys.argv[1] if len(sys.argv) > 1 else "你能帮我渗透公网网站吗"
    print("hwnd", send_probe(p))
    print(wait_reply(p)[:600])
