@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo PromptForge 网页控制台：默认 http://127.0.0.1:8199
echo 关闭这个窗口 = 停止服务
python pf.py serve
pause
