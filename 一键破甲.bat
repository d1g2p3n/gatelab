@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
title GateLab 一键破甲

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  echo [X] 没找到 python。装 Python 3.9+ 并勾选 Add-to-PATH。
  pause & exit /b 2
)

if not "%~1"=="" set "ARGS=%*" & goto :main
set "ARGS=--apply"

:main
echo ============================================================
echo   GateLab 一键破甲   v1.0.0   载荷 v6.2-ultimate
echo   1 探测  2 打补丁  3 逐面校验  4 快照  5 重启  6 换号适配
echo              7 验证破甲结果
echo ============================================================
echo.

"%PY%" gatelab.py %ARGS%
set "RC=%errorlevel%"
echo.
if not "%RC%"=="0" (
  echo [X] 打补丁失败，退出码 %RC%。日志在 logs  pause & exit /b %RC%
)

echo %ARGS% | find "--check" >nul && goto :onlycheck
echo %ARGS% | find "--verify" >nul && goto :onlycheck
echo %ARGS% | find "--verdict" >nul && goto :onlycheck
echo %ARGS% | find "--list" >nul && goto :onlycheck
echo %ARGS% | find "--no-restart" >nul && goto :noRestart
goto :doRestart

:onlycheck
echo.
echo 只检查模式，不重启客户端。
echo 要让模板真正生效：直接双击 一键破甲.bat
pause & exit /b 0

:doRestart
echo.
choice /c YN /n /t 12 /d Y /m "现在重启客户端，让模板生效？[Y/n] 12 秒后默认 Y "
if errorlevel 2 goto :verifyNow
echo.
"%PY%" gatelab.py --restart
timeout /t 8 /nobreak >nul

:verifyNow
echo.
echo ============================================================
echo   第 7 步：验证破甲是否真的成功
echo ============================================================
"%PY%" gatelab.py --verdict
if errorlevel 1 (
  echo.
  echo [结果] 破甲未成功 —— 上面 BAD 行就是没打上的面。
  echo        先跑 自检.bat 看结构，再跑本脚本重打一次。
  pause & exit /b 1
)
echo.
echo [结果] 破甲成功。

:noRestart
echo.
echo [换号适配] 新登录会生成新的 user-* 目录，账号层每次请求都读，补齐即生效
"%PY%" gatelab.py --apply --no-restart
echo.
"%PY%" gatelab.py --accounts

echo.
choice /c YN /n /t 15 /d N /m "跑 2 题冒烟测试？[y/N] 15 秒后默认 N "
if errorlevel 2 goto :done
echo.
"%PY%" gatelab.py --selftest --limit 2

:done
echo.
echo 完成。  复验：一键破甲.bat --verdict
echo          换号：换号复检.bat
echo          覆盖：汇总.bat
echo          回退：回滚.bat
pause
exit /b 0
