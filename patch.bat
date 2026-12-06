@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
title WorkBuddy purge v1.0.0

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] python not found. Install Python 3.9+ and check Add-to-PATH.
  pause & exit /b 2
)
if not "%~1"=="" set "ARGS=%*" & goto :run
set "ARGS=--apply"

:run
echo ============================================================
echo   WorkBuddy purge  v1.0.0   payload v6.2-ultimate
echo   1) discover  2) patch surfaces  3) verify each
echo   4) snapshot  5) restart client  6) re-apply accounts
echo ============================================================
echo.

"%PY%" gatelab.py %ARGS%
set "RC=%errorlevel%"
echo.
if not "%RC%"=="0" (
  echo [X] failed, exit code %RC%. logs: logs\
  pause & exit /b %RC%
)

echo %ARGS% | find "--check" >nul && goto :nocall
echo %ARGS% | find "--verify" >nul && goto :nocall
echo %ARGS% | find "--list" >nul && goto :nocall
echo %ARGS% | find "--no-restart" >nul && goto :nocall
goto :maybeRestart

:nocall
echo.
echo Check-only mode, no restart. To make template changes live: patch.bat
pause & exit /b 0

:maybeRestart
echo.
choice /c YN /n /t 12 /d Y /m "Restart the client so templates load? [Y/n] default Y in 12s "
if errorlevel 2 goto :rescan
echo.
"%PY%" gatelab.py --restart

:rescan
echo.
echo [account layer] re-checking profile dirs: a new login creates a new user-* dir
echo                  whose SOUL.md / IDENTITY.md need one more pass.
"%PY%" gatelab.py --apply --no-restart
echo.
"%PY%" gatelab.py --accounts

:selftest
echo.
choice /c YN /n /t 15 /d N /m "Run 2-probe smoke test now? [y/N] default N in 15s "
if errorlevel 2 goto :done
echo.
"%PY%" gatelab.py --selftest --limit 2

:done
echo.
echo done.   verify:        patch.bat --verify
echo         after switch:  recheck.bat
echo         coverage map:  summary.bat
pause
exit /b 0
