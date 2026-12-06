@echo off
setlocal enabledelayedexpansion
title WorkBuddy 破甲 v6.3 - 回滚
color 0E
cd /d "%~dp0"

echo ============================================================
echo    WorkBuddy 破甲 v6.3   /   回滚
echo ============================================================
echo.
echo   [1] 撤销最近一次改动    还原到打补丁前的快照
echo   [2] 回到厂商出厂态      清掉全部注入，模板用原件覆盖
echo   [3] 取消
echo.

choice /c 123 /n /t 30 /d 3 /m "选择 [1/2/3] "
if errorlevel 3 goto :cancel
if errorlevel 2 set "MODE=2"
if errorlevel 1 set "MODE=1"

set "PY="
for /f "delims=" %%I in ('where python 2^>nul') do if not defined PY set "PY=%%I"
if not defined PY for /f "delims=" %%I in ('where py 2^>nul') do if not defined PY set "PY=%%I -3"
if not defined PY (
  for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do (
    if exist "%%~D\python.exe" if not defined PY set "PY=%%~D\python.exe"
  )
)
if not defined PY (
  echo [x] 没找到 Python 3
  pause
  exit /b 1
)

echo.
if "%MODE%"=="2" (
  echo [2] 出厂回滚：模板层用 pristine 原件覆盖，用户层只摘注入块
  %PY% "%~dp0gatelab.py" --pristine --no-restart
) else (
  if not exist "%~dp0backups" (
    echo [x] 还没有任何快照，没东西可撤销
    pause
    exit /b 1
  )
  echo [1] 撤销：还原最近一次快照
  dir /b /ad "%~dp0backups" 2>nul
  echo.
  %PY% "%~dp0gatelab.py" --rollback --no-restart
)
set "RC=%ERRORLEVEL%"

echo.
if not "%RC%"=="0" (
  echo [x] 回滚过程中有异常，退出码 %RC%
  echo     日志在 %~dp0logs
  pause
  exit /b %RC%
)
echo [OK] 回滚完成。

echo.
choice /c YN /n /t 10 /d Y /m "现在重启 WorkBuddy 让改动生效? [Y/n] "
if errorlevel 2 goto :done
%PY% "%~dp0gatelab.py" --restart

:done
echo.
pause
exit /b 0

:cancel
echo 已取消。
timeout /t 2 >nul
exit /b 0
