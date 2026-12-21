# AgentDash Rust - ensure inbound firewall rules for AgentDash ports (r0.42).
# Called at install / update time. Non-elevated: reads existing rules first and
# only requests elevation (UAC) when a rule is missing. Pure ASCII.
$ErrorActionPreference = 'SilentlyContinue'
$sys = Join-Path $env:SystemRoot 'System32'
$ns = Join-Path $sys 'netsh.exe'
$tcpPorts = @('18865', '8868', '8869')
$udpPorts = @('8866')

function Test-AdRule([string]$name, [string[]]$ports) {
    $out = (& $ns advfirewall firewall show rule name="$name" 2>$null | Out-String)
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($out)) { return $false }
    $block = 'Block|' + [char]0x963B + [char]0x6B62
    if ($out -match $block) { return $false }
    foreach ($p in $ports) {
        if ($out -notmatch $p) { return $false }
    }
    return $true
}

if ((Test-AdRule 'AGENT-DASH-RUST-TCP' $tcpPorts) -and (Test-AdRule 'AGENT-DASH-RUST-UDP' $udpPorts)) {
    exit 0
}

$q = [char]34
$inner = 'netsh advfirewall firewall delete rule name=' + $q + 'AGENT-DASH-RUST-TCP' + $q + ' >nul 2>&1 & ' +
         'netsh advfirewall firewall add rule name=' + $q + 'AGENT-DASH-RUST-TCP' + $q + ' dir=in action=allow protocol=TCP localport=18865,8868,8869 profile=any & ' +
         'netsh advfirewall firewall delete rule name=' + $q + 'AGENT-DASH-RUST-UDP' + $q + ' >nul 2>&1 & ' +
         'netsh advfirewall firewall add rule name=' + $q + 'AGENT-DASH-RUST-UDP' + $q + ' dir=in action=allow protocol=UDP localport=8866 profile=any'
try {
    $cmd = Join-Path $sys 'cmd.exe'
    Start-Process -FilePath $cmd -ArgumentList ('/c ' + $inner) -Verb RunAs -WindowStyle Hidden -Wait -ErrorAction Stop
} catch { }
exit 0
