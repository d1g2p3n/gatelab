@echo off
chcp 936 >nul
cd /d "%~dp0"
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 找不到 python，请先装 Python 3.9+ 并勾选 Add to PATH
  pause
  exit /b 2
)
echo === WorkBuddy 破甲覆盖矩阵 · 汇总 ===
echo.
"%PY%" selftest\run_all.py --rescore latest
echo.
echo 报告： GateLab\runs\latest.txt 指向的 REPORT.md
pause