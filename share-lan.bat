@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "TOKEN="
set /p TOKEN=访问口令（留空 = 不校验，同一网络谁都能开）: 
if "%TOKEN%"=="" (
  python pf.py serve --host lan
) else (
  python pf.py serve --host lan --token "%TOKEN%"
)
pause
