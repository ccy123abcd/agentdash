# 右键「以管理员身份运行」同目录的 install-watchdog-task.bat 一次即可。
# 注册系统级任务 AgentDashWatchdog：SYSTEM 账户、开机即运行、每 1 分钟巡检。
# 路径基于本脚本所在目录，整个文件夹挪到任何位置都不用改。
$ErrorActionPreference = "Stop"
try {
    $svc = New-Object -ComObject Schedule.Service
    $svc.Connect()
    $root = $svc.GetFolder("\")

    $td = $svc.NewTask(0)
    $td.RegistrationInfo.Author = "AgentDash"
    $td.RegistrationInfo.Description = "AgentDash watchdog: boot + every 1 min, restart dashboard if down."

    $s = $td.Settings
    $s.Enabled = $true
    $s.StartWhenAvailable = $true
    $s.RunOnlyIfNetworkAvailable = $false
    $s.AllowStartIfOnBatteries = $true
    $s.DisallowStartIfOnBatteries = $false
    $s.StopIfGoingOnBatteries = $false
    $s.MultipleInstances = 2
    $s.ExecutionTimeLimit = "PT5M"
    $s.RestartCount = 3
    $s.RestartInterval = "PT1M"
    $s.Priority = 7
    $s.Hidden = $false
    $s.RunOnlyIfLoggedOn = $false

    $p = $td.Principals.Create()
    $p.Id = "Author"
    $p.UserId = "SYSTEM"
    $p.LogonType = 5
    $p.RunLevel = 1

    $py = Join-Path $PSScriptRoot "runtime\python\pythonw.exe"
    $wd = Join-Path $PSScriptRoot "dashboard"
    $wdg = Join-Path $wd "watchdog.py"
    $a = $td.Actions.Create(0)
    $a.Path = $py
    $a.Arguments = ('"' + $wdg + '" --once')
    $a.WorkingDirectory = $wd

    $t = $td.Triggers.Create(1)
    $t.Enabled = $true
    $t.StartBoundary = "2026-11-02T00:00:00"
    $t.Repetition.Interval = "PT1M"
    $t.Repetition.Duration = "PT0S"

    $root.RegisterTaskDefinition("AgentDashWatchdog", $td, 6, $null, $null, 5, $null)
    Write-Host "OK: AgentDashWatchdog registered (SYSTEM, boot + every 1 min)"
} catch {
    Write-Host "FAILED: $($_.Exception.Message)"
    Write-Host "Please run as Administrator."
}
