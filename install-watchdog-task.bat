@echo off
chcp 65001 >nul
REM 右键“以管理员身份运行”本文件一次，即可注册系统级看门狗任务 AgentDashWatchdog。
REM 作用：SYSTEM 账户、开机即运行、每 1 分钟巡检看板，挂掉(含卡死)自动拉起，完全不依赖 WorkBuddy。
REM 卸载：taskschd.msc → 任务计划程序库 → 删除 AgentDashWatchdog

echo 正在注册系统级看门狗任务（需要管理员权限）...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-watchdog-task.ps1"
echo.
pause
