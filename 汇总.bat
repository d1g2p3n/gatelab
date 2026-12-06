@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
title GateLab 汇总

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 没找到 python。
  pause & exit /b 2
)

echo 重新打分最近一批覆盖矩阵……
"%PY%" gatelab.py --rescore latest
echo.
pause
exit /b 0
