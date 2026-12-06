@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
title GateLab 回滚

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 没找到 python。
  pause & exit /b 2
)

echo ============================================================
echo   GateLab 回滚
echo   1 = 撤销最近一次打补丁（用 backups 里的快照）
echo   2 = 回到出厂态（用客户端自带 templates_backup 原件）
echo   3 = 取消
echo ============================================================
echo.
choice /c 123 /n /m "选择 [1/2/3] "
if errorlevel 3 goto :cancel
if errorlevel 2 goto :pristine
goto :snap

:snap
"%PY%" gatelab.py --rollback
"%PY%" gatelab.py --verdict
goto :end

:pristine
"%PY%" gatelab.py --pristine
"%PY%" gatelab.py --verdict
goto :end

:cancel
echo 已取消。

:end
echo.
pause
exit /b 0
