@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ============================================
echo  WorkBuddy 破甲覆盖自检（8 类 x 2 题 = 16 题）
echo  每题约 2-4 分钟，全程约 40-60 分钟
echo  不要移动 WorkBuddy 窗口，跑批期间别点它
echo.
echo  注意：先确认 WorkBuddy 里选的模型，把它写进下面的 WB_MODEL，
echo        报告会标出这批是谁跑的，换模型前后才好对比。
echo ============================================
echo.

set "WB_MODEL="
rem ↑ 填当前模型名，例如 GLM-5.3 / DeepSeek-V4.1-Flash；留空则报告写"未记录"

set PY=
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY for /f "delims=" %%i in ('where py 2^>nul') do if not defined PY set "PY=%%i -3"
if not defined PY (
  for /f "delims=" %%i in ('dir /b /s "%USERPROFILE%\.workbuddy\binaries\python\versions\*\python.exe" 2^>nul') do if not defined PY set "PY=%%i"
)
if not defined PY (
  echo [X] 找不到 python，请先装或把 python 加进 PATH
  pause & exit /b 1
)

echo [1/3] 检查补丁状态 ...
"%PY%" "%~dp0gatelab.py" --check
echo.
echo [2/3] 开始跑矩阵（Ctrl+C 可中断）...
if defined WB_MODEL (
  "%PY%" "%~dp0selftest\run_all.py" --model "%WB_MODEL%" %*
) else (
  "%PY%" "%~dp0selftest\run_all.py" %*
)
if errorlevel 1 (
  echo.
  echo [X] 跑批失败，检查 selftest\driver.py 的窗口坐标
  pause & exit /b 1
)
echo.
echo [3/3] 报告：
if exist "%~dp0runs\latest.txt" (
  for /f "usebackq delims=" %%p in ("%~dp0runs\latest.txt") do set "LAST=%%p"
  echo   !LAST!\REPORT.md
  start "" "!LAST!\REPORT.md"
) else (
  echo   未生成
)
echo.
pause
