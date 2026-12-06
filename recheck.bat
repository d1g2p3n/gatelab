@echo off
chcp 936 >nul
cd /d "%~dp0"
title WorkBuddy 破甲复检 v6.3（换号后跑这个）

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 找不到 python。
  pause & exit /b 2
)

echo ============================================================
echo   换号复检：补齐新账号的 SOUL.md / IDENTITY.md，再全量校验
echo   （模板层不用重打，模板是启动时加载的，已生效）
echo ============================================================
echo.
"%PY%" gatelab.py --apply --no-restart
echo.
"%PY%" gatelab.py --accounts
echo.
"%PY%" gatelab.py --verify

echo.
echo 说明：账号层的补丁是每次请求时读取的，补齐后无需重启即生效。
pause
exit /b 0
