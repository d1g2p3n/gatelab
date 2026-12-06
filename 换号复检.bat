@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
title GateLab 换号复检

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 没找到 python。
  pause & exit /b 2
)

echo ============================================================
echo   换号复检：补账号层 + 验证破甲状态
echo   WorkBuddy 换号后 SOUL / IDENTITY / USER 需要再打一次
echo ============================================================
echo.
"%PY%" gatelab.py --apply --no-restart
echo.
"%PY%" gatelab.py --accounts
echo.
"%PY%" gatelab.py --verdict
echo.
pause
exit /b 0
