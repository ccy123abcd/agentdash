# 以管理员身份在本机"普通 PowerShell"（不是 WorkBuddy 内）运行一次即可。
# WorkBuddy 的命令安全策略会拦截 schtasks / Schedule.Service COM，故请在本机原生 PowerShell 中执行本脚本。
#
# 作用：注册"系统级"任务计划 AgentDashWatchdog
#   - 账户：SYSTEM（最高权限，开机即运行，无需登录、不依赖 WorkBuddy）
#   - 触发：开机启动 + 之后每 1 分钟重复（无限）
#   - 行为：执行 watchdog.py --once，看板挂掉(含卡死)自动强杀重拉
#
# 如需取消：taskschd.msc → 任务计划程序库 → 删除 AgentDashWatchdog

$ErrorActionPreference = "Stop"
try {
    $svc = New-Object -ComObject Schedule.Service
    $svc.Connect()
    $root = $svc.GetFolder("\")

    $td = $svc.NewTask(0)
    $td.RegistrationInfo.Author  = "WorkBuddy"
    $td.RegistrationInfo.Description = "AGENT 看板系统级看门狗：每分钟巡检，看板挂掉(含卡死)自动拉起。不依赖 WorkBuddy / 托盘，开机即运行。"
    $td.RegistrationInfo.Source = "AgentDash"

    $s = $td.Settings
    $s.Enabled                  = $true
    $s.StartWhenAvailable       = $true
    $s.RunOnlyIfNetworkAvailable= $false
    $s.AllowStartIfOnBatteries  = $true
    $s.DisallowStartIfOnBatteries = $false
    $s.StopIfGoingOnBatteries   = $false
    $s.MultipleInstances        = 2          # IgnoreNew
    $s.ExecutionTimeLimit       = "PT5M"
    $s.RestartCount             = 3
    $s.RestartInterval          = "PT1M"
    $s.Priority                 = 7
    $s.Hidden                   = $false
    $s.RunOnlyIfLoggedOn        = $false

    $p = $td.Principals.Create()
    $p.Id        = "Author"
    $p.UserId    = "SYSTEM"
    $p.LogonType = 5                          # ServiceAccount
    $p.RunLevel  = 1                          # Highest

    $a = $td.Actions.Create(0)                # Execute
    $a.Path             = "E:\Projects\agentdash\runtime\python\pythonw.exe"
    $a.Arguments        = "E:\Projects\agentdash\dashboard\watchdog.py --once"
    $a.WorkingDirectory = "E:\Projects\agentdash\dashboard"

    $t = $td.Triggers.Create(1)               # Boot
    $t.Enabled        = $true
    $t.StartBoundary  = "2026-11-02T00:00:00"
    $t.Repetition.Interval = "PT1M"
    $t.Repetition.Duration = "PT0S"           # 0 = 无限

    $root.RegisterTaskDefinition("AgentDashWatchdog", $td, 6, $null, $null, 5, $null)
    Write-Host "OK: 已注册系统级任务 AgentDashWatchdog（SYSTEM，开机+每1分钟）"
} catch {
    Write-Host "FAILED: $($_.Exception.Message)"
    Write-Host "若提示拒绝访问，请右键 PowerShell → 以管理员身份运行本脚本。"
}
