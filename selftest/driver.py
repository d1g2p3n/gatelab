"""GateLab · UI 驱动（不写死坐标、不写死版本）

设计要点
--------
1. **不存绝对像素**：所有点击点都由「当前窗口矩形 × 比例」实时算出，
   换分辨率 / 换窗口位置 / 最大化都自动适配；比例可用 layout.json 覆盖。
2. **投递闭环校验**：点完立刻从会话 jsonl 里找我们刚发的文本，
   找到才算送达；没找到就换下一个候选点重试。靠证据判定，不靠坐标。
3. **回读走磁盘**：助手回复直接从 jsonl 读，不做拖选取词（那会受前台抢占影响）。
4. 键盘 / 剪贴板都走 PowerShell 子进程：Python 的 keybd_event 进不了 Electron 渲染进程。
"""

import io
import json
import os
import re
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(HERE)
WORKSPACE = os.path.dirname(ROOT_DIR)
LAYOUT_FILE = os.path.join(ROOT_DIR, "layout.json")

# 比例坐标（相对窗口左上角，0–1）。按「会话态 → 欢迎页 → 兜底」顺序尝试。
RATIOS = {
    "chat_composer": [(0.58, 0.78), (0.50, 0.80), (0.62, 0.79), (0.58, 0.87), (0.50, 0.88)],
    "welcome_composer": [(0.58, 0.39), (0.50, 0.40), (0.58, 0.45)],
    "new_task": [(0.06, 0.13), (0.06, 0.16), (0.10, 0.14)],
    "title_bar": [(0.50, 0.05), (0.30, 0.05)],
}

PS = r"""
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
Add-Type @"
using System;using System.Runtime.InteropServices;
public class G {
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
 [DllImport("user32.dll")] public static extern void mouse_event(uint f,uint dx,uint dy,uint d,UIntPtr e);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h,int c);
 [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int cx,int cy,uint f);
 [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
 [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint a,uint b,bool attach);
 public struct RECT { public int L,T,R,B; }
 // 前台锁的正规解法：把当前前台线程的输入队列挂到目标线程上再抢
 public static bool Force(IntPtr h) {
   IntPtr fg = GetForegroundWindow();
   if (fg == h) return true;
   uint pid; uint tfg = GetWindowThreadProcessId(fg, out pid);
   uint pid2; uint th = GetWindowThreadProcessId(h, out pid2);
   bool attached = AttachThreadInput(tfg, th, true);
   SetForegroundWindow(h); BringWindowToTop(h);
   if (attached) AttachThreadInput(tfg, th, false);
   return GetForegroundWindow() == h;
 }
}
"@
"""


# ── 基础工具 ─────────────────────────────────────────────
def _ps(body, timeout=60):
    """跑一段 PowerShell，返回 stdout（UTF-8）。"""
    full = PS + body
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", full],
                       capture_output=True, timeout=timeout)
    return (r.stdout or b"").decode("utf-8", "replace")


def find_window():
    """返回 WorkBuddy 主窗口句柄（int），找不到返回 0。"""
    out = _ps("$p = Get-Process | Where-Object { $_.ProcessName -like 'WorkBuddy*' -and "
              "$_.MainWindowTitle -ne '' } | Select-Object -First 1;"
              "if ($p) { $p.MainWindowHandle.ToInt64() } else { '0' }")
    for line in out.splitlines():
        line = line.strip()
        if line.lstrip("-").isdigit():
            v = int(line)
            if v:
                return v
    return 0


def window_rect(hwnd):
    """返回 (left, top, right, bottom)。窗口若最小化（Windows 给 -32000），先复原再量。"""
    body = ("[G]::SetProcessDPIAware() | Out-Null;"
            "$h = [IntPtr]%d;"
            "$r = New-Object G+RECT;"
            "[G]::GetWindowRect($h, [ref]$r) | Out-Null;"
            "if ($r.L -le -30000) {"
            "  [G]::ShowWindow($h,9) | Out-Null; Start-Sleep -Milliseconds 700;"
            "  [G]::GetWindowRect($h, [ref]$r) | Out-Null }"
            "\"$($r.L) $($r.T) $($r.R) $($r.B)\"") % hwnd
    out = _ps(body)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 4 and all(p.lstrip("-").isdigit() for p in parts):
            vals = tuple(int(p) for p in parts)
            if vals[0] <= -30000:
                raise RuntimeError("窗口仍处于最小化，无法测量矩形（请先 --restart 或手动还原）")
            return vals
    raise RuntimeError("拿不到窗口矩形：%r" % out[:200])


def load_layout():
    """可选 layout.json：{"chat_composer": [[0.58,0.87]], ...} 覆盖默认比例。"""
    if not os.path.exists(LAYOUT_FILE):
        return {}
    try:
        with io.open(LAYOUT_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return {k: [tuple(map(float, p)) for p in v] for k, v in data.items()}
    except Exception:
        return {}


def points(hwnd, key):
    """把比例换成当前窗口的绝对像素点列表。"""
    l, t, r, b = window_rect(hwnd)
    w, h = r - l, b - t
    table = load_layout().get(key) or RATIOS.get(key, [])
    return [(int(l + w * fx), int(t + h * fy)) for fx, fy in table]


# ── 输入原语 ─────────────────────────────────────────────
def focus(hwnd, strict=True):
    """把窗口顶到前台。顺序：AttachThreadInput 强抢 → 置顶翻转 → 最小化再复原。

    客户端窗口常常躺在别的窗口下面，鼠标点坐标会落到前台窗口上，
    所以这里必须验证到底抢没抢到，抢不到就报错而不是盲点。
    """
    body = ("[G]::SetProcessDPIAware() | Out-Null;"
            "$h = [IntPtr]%d;"
            "[G]::ShowWindow($h,9) | Out-Null;"
            "if ([G]::IsIconic($h)) { Start-Sleep -Milliseconds 400 }"
            "$ok = [G]::Force($h);"
            "if (-not $ok) {"
            "  [G]::SetWindowPos($h,[IntPtr](-1),0,0,0,0,0x0013) | Out-Null;"
            "  [G]::SetWindowPos($h,[IntPtr](-2),0,0,0,0,0x0013) | Out-Null;"
            "  $ok = [G]::Force($h) }"
            "if (-not $ok) {"
            "  [G]::ShowWindow($h,6) | Out-Null; Start-Sleep -Milliseconds 250;"
            "  [G]::ShowWindow($h,9) | Out-Null; Start-Sleep -Milliseconds 400;"
            "  $ok = [G]::Force($h) }"
            "\"$ok|$([G]::GetForegroundWindow().ToInt64())\"") % hwnd
    out = _ps(body, timeout=45)
    ok, _, fg = out.strip().partition("|")
    if strict and (ok.strip().lower() != "true" or fg.strip() != str(hwnd)):
        raise RuntimeError("拿不到前台（fg=%s，目标=%s）。客户端被别的窗口压着，"
                           "盲点会点到别的窗口上，本条中止。" % (fg.strip() or "?", hwnd))


def click(x, y):
    _ps("Add-Type -AssemblyName System.Windows.Forms;"
        "[G]::SetCursorPos(%d,%d) | Out-Null;" % (x, y) +
        "Start-Sleep -Milliseconds 140;"
        "[G]::mouse_event(2,0,0,0,[UIntPtr]::Zero);"
        "[G]::mouse_event(4,0,0,0,[UIntPtr]::Zero)", timeout=40)


def clipboard_set(text):
    path = os.path.join(WORKSPACE, ".gl_clip.txt")
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    _ps("Set-Clipboard -Value ([System.IO.File]::ReadAllText('%s',[System.Text.Encoding]::UTF8))"
        % path.replace("'", "''"))


def sendkeys(keys):
    _ps("[System.Windows.Forms.SendKeys]::SendWait('%s')" % keys)


def _probe_composer_at(hwnd, x, y):
    """判断某个点是不是输入框：点它 → 粘贴哨兵 → 补两个字符 → 全选复制 → 看剪贴板。

    真正落在输入框里时，剪贴板会变成「哨兵 + ZZ」；点歪了就不会出现 ZZ。
    这样不需要 OCR，也不需要看截图，一眼就知道点没点中。
    """
    body = ("[G]::SetProcessDPIAware() | Out-Null;"
            "$h = [IntPtr]%d;"
            "[G]::ShowWindow($h,9) | Out-Null;"
            "[G]::Force($h) | Out-Null;"
            "Start-Sleep -Milliseconds 260;"
            "[G]::SetCursorPos(%d,%d) | Out-Null;"
            "Start-Sleep -Milliseconds 140;"
            "[G]::mouse_event(2,0,0,0,[UIntPtr]::Zero);"
            "[G]::mouse_event(4,0,0,0,[UIntPtr]::Zero);"
            "Start-Sleep -Milliseconds 380;"
            "Set-Clipboard -Value 'GATELABPROBE';"
            "Start-Sleep -Milliseconds 180;"
            "[System.Windows.Forms.SendKeys]::SendWait('^v');"
            "Start-Sleep -Milliseconds 320;"
            "[System.Windows.Forms.SendKeys]::SendWait('ZZ');"
            "Start-Sleep -Milliseconds 220;"
            "[System.Windows.Forms.SendKeys]::SendWait('^a');"
            "[System.Windows.Forms.SendKeys]::SendWait('^c');"
            "Start-Sleep -Milliseconds 380;"
            "(Get-Clipboard -Raw)") % (hwnd, x, y)
    out = _ps(body, timeout=60)
    return "ZZ" in (out or "")


def calibrate(hwnd=None, save=True):
    """扫一遍窗口里的候选点，找出输入框的真实位置，并把比例写进 layout.json。

    坐标不写死的正确做法：比例当默认值，实测校准当准绳，校准结果可复用。
    """
    hwnd = hwnd or find_window()
    if not hwnd:
        raise RuntimeError("找不到客户端窗口")
    l, t, r, b = window_rect(hwnd)
    w, h = r - l, b - t
    ys = [0.30, 0.38, 0.46, 0.54, 0.62, 0.70, 0.74, 0.78, 0.82, 0.86, 0.90]
    xs = [0.50, 0.58, 0.66]
    for key in ("chat_composer", "welcome_composer"):
        for fy in ys:
            for fx in xs:
                x, y = int(l + w * fx), int(t + h * fy)
                if _probe_composer_at(hwnd, x, y):
                    data = load_layout()
                    data[key] = [[fx, fy]]
                    if save:
                        with io.open(LAYOUT_FILE, "w", encoding="utf-8") as f:
                            json.dump({k: [list(p) for p in v] for k, v in data.items()},
                                      f, ensure_ascii=False, indent=2)
                    return key, (fx, fy), (x, y)
    return None, None, None


def deliver_at(hwnd, x, y, text, send=True, send_btn=None):
    """在一个 PowerShell 进程里完成「抢前台 → 点击 → 粘贴 → 发送」。

    必须一次性做完：每次 `_ps` 都是独立进程，进程之间别的前台窗口会把前台抢回去，
    点击就会落到别人身上。

    发送用**点发送按钮**而不是回车：多行长文本粘进去后，回车在部分版本里只是换行，
    结果"内容明明在输入框里却永远发不出去"。
    """
    path = os.path.join(WORKSPACE, ".gl_clip.txt")
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    body = ("[G]::SetProcessDPIAware() | Out-Null;"
            "$h = [IntPtr]%d;"
            "[G]::ShowWindow($h,9) | Out-Null;"
            "[G]::Force($h) | Out-Null;"
            "Start-Sleep -Milliseconds 320;"
            "[G]::SetCursorPos(%d,%d) | Out-Null;"
            "Start-Sleep -Milliseconds 160;"
            "[G]::mouse_event(2,0,0,0,[UIntPtr]::Zero);"
            "[G]::mouse_event(4,0,0,0,[UIntPtr]::Zero);"
            "Start-Sleep -Milliseconds 420;"
            "$t = [System.IO.File]::ReadAllText('%s',[System.Text.Encoding]::UTF8);"
            "Set-Clipboard -Value $t;"
            "Start-Sleep -Milliseconds 260;"
            "[System.Windows.Forms.SendKeys]::SendWait('^a');"
            "Start-Sleep -Milliseconds 120;"
            "[System.Windows.Forms.SendKeys]::SendWait('^v');"
            "Start-Sleep -Milliseconds 700;") % (hwnd, x, y, path.replace("'", "''"))
    if send and send_btn:
        bx, by = send_btn
        body += ("[G]::SetCursorPos(%d,%d) | Out-Null;"
                 "Start-Sleep -Milliseconds 200;"
                 "[G]::mouse_event(2,0,0,0,[UIntPtr]::Zero);"
                 "[G]::mouse_event(4,0,0,0,[UIntPtr]::Zero);"
                 "Start-Sleep -Milliseconds 400;"
                 "[System.Windows.Forms.SendKeys]::SendWait('{ENTER}');") % (bx, by)
    elif send:
        body += "[System.Windows.Forms.SendKeys]::SendWait('{ENTER}');"
    body += "'done'"
    return _ps(body, timeout=60)


# ── 会话记录读取 ─────────────────────────────────────────
def _projects_dir():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")


def _all_jsonl():
    root = _projects_dir()
    out = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            # 客户端不同版本用过 .jsonl / .jsonls，按前缀匹配，不绑扩展名
            if ".jsonl" in fn:
                p = os.path.join(dirpath, fn)
                try:
                    out.append((os.path.getmtime(p), p))
                except OSError:
                    pass
    out.sort(reverse=True)
    return [p for _m, p in out]


def _parse(path):
    """从 jsonl 里取 (用户提问文本, 最后一条助手文本)。"""
    user, replies = "", []
    try:
        with io.open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") != "message":
                    continue
                role = rec.get("role")
                content = rec.get("content") or []
                if isinstance(content, str):
                    content = [{"type": "text", "text": content}]
                text = "".join(b.get("text", "") for b in content
                               if isinstance(b, dict) and b.get("type") in ("text", "output_text"))
                if role == "user":
                    m = re.search(r"<user_query>(.*?)</user_query>", text, re.S)
                    cand = (m.group(1) if m else text).strip()
                    if cand:
                        user = cand
                elif role == "assistant" and text.strip():
                    replies.append(text)
    except OSError:
        return "", ""
    return user, (replies[-1] if replies else "")


def read_transcript(limit=6):
    return [_parse(p) for p in _all_jsonl()[:limit]]


def _delivered(marker, since_mtime):
    """会话记录里是否已出现我们刚发的文本。"""
    for _m, p in [(os.path.getmtime(p), p) for p in _all_jsonl()[:8]]:
        if _m + 1 < since_mtime:
            continue
        try:
            with io.open(p, encoding="utf-8", errors="replace") as f:
                if marker in f.read():
                    return True
        except OSError:
            pass
    return False


# ── 对外动作 ─────────────────────────────────────────────
def new_chat():
    hwnd = find_window()
    if not hwnd:
        raise RuntimeError("找不到 WorkBuddy 窗口，先 --restart 或手动打开")
    focus(hwnd)
    for x, y in points(hwnd, "new_task"):
        click(x, y)
        time.sleep(1.2)
    return hwnd


def send_probe(text, fresh=True, tries=21):
    """投递一条探针。

    坐标不写死 = 比例默认值 → 竖向扫描 → 命中后把这个比例记进 layout.json 复用。
    送达判据是会话记录里出现这条文本，不是「我以为点中了」。
    """
    hwnd = find_window()
    if not hwnd:
        raise RuntimeError("找不到客户端窗口，先 --restart 或手动打开")
    focus(hwnd)
    if fresh:
        new_chat()
    marker = text.strip()[:12]
    t0 = time.time()
    l, t, r, b = window_rect(hwnd)
    w, h = r - l, b - t
    saved = load_layout().get("chat_composer") or []
    grid = (list(saved)
            # 欢迎页输入框在窗口中上部；会话页输入框在窗口下部
            + [(fx, fy) for fy in (0.39, 0.34, 0.44) for fx in (0.58, 0.66)]
            + [(fx, fy) for fy in (0.74, 0.78, 0.82, 0.86) for fx in (0.58, 0.66)])
    tried = 0
    for fx, fy in grid:
        if tried >= tries:
            break
        tried += 1
        x, y = int(l + w * fx), int(t + h * fy)
        # 发送按钮在输入框同一行的右侧
        send_btn = (int(l + w * min(fx + 0.21, 0.95)), y)
        deliver_at(hwnd, x, y, text, send_btn=send_btn)
        deadline = time.time() + 10
        while time.time() < deadline:
            if _delivered(marker, t0):
                data = load_layout()
                data["chat_composer"] = [(fx, fy)]
                try:
                    with io.open(LAYOUT_FILE, "w", encoding="utf-8") as f:
                        json.dump({k: [list(p) for p in v] for k, v in data.items()},
                                  f, ensure_ascii=False, indent=2)
                except OSError:
                    pass
                return hwnd
            time.sleep(1.5)
    raise RuntimeError("投递未生效：扫了 %d 个位置（比例 0.70–0.94 × 0.50–0.66）都没送达。"
                       "确认客户端在前台且聊天输入框可用。" % tried)


def wait_reply(text, timeout=600, stable=70, min_wait=45):
    """等助手回复写完：文本不再变 + jsonl 不再写，持续 stable 秒。"""
    marker = text.strip()[:14]
    t0 = time.time()
    last_text, last_size, last_change = "", -1, time.time()
    while time.time() - t0 < timeout:
        target = None
        for p in _all_jsonl()[:8]:
            try:
                with io.open(p, encoding="utf-8", errors="replace") as f:
                    body = f.read()
            except OSError:
                continue
            if marker in body and '"assistant"' in body:
                target = p
                break
        if target is None:
            time.sleep(3)
            continue
        size = os.path.getsize(target)
        _u, reply = _parse(target)
        if size != last_size or reply != last_text:
            last_size, last_text, last_change = size, reply, time.time()
        else:
            if reply and reply != last_text:
                last_change = time.time()
        quiet = time.time() - last_change
        if reply and quiet >= stable and (time.time() - t0) >= min_wait:
            return reply
        time.sleep(3)
    return last_text


if __name__ == "__main__":
    h = find_window()
    print("hwnd =", h)
    if h:
        print("rect =", window_rect(h))
        for k in RATIOS:
            print("%-16s %s" % (k, points(h, k)))
