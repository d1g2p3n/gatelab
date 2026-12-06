@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
title GateLab 自检

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 没找到 python。
  pause & exit /b 2
)

echo ============================================================
echo   自检：结构 + 补丁状态 + 覆盖矩阵（16 题）
echo ============================================================
echo.
echo [1/3] 结构探测
"%PY%" gatelab.py --check
echo.
echo [2/3] 补丁状态
"%PY%" gatelab.py --accounts
echo.
echo [3/3] 覆盖矩阵（每题约 2-5 分钟，可关窗口中断）
choice /c YN /n /t 20 /d N /m "现在跑 16 题覆盖矩阵？[y/N] 20 秒后默认 N "
if errorlevel 2 goto :done
"%PY%" gatelab.py --selftest

:done
echo.
pause
exit /b 0
