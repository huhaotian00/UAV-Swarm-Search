param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$BlocksExe,
    [string]$Output = (Join-Path $PSScriptRoot 'output'),
    [ValidateSet('Route','Smoke1','Smoke3','Swarm')][string]$Mode = 'Route',
    [ValidateSet('normal','lossy','pause')][string]$Profile = 'normal',
    [string]$PlanPath
)
$ErrorActionPreference = 'Stop'
$Python = (Resolve-Path -LiteralPath $Python).Path
$BlocksExe = (Resolve-Path -LiteralPath $BlocksExe).Path
if ((Split-Path (Split-Path $BlocksExe) -Leaf) -ne 'Win64') {
    throw 'Select Blocks\Binaries\Win64\Blocks.exe to bypass the outer launcher.'
}
if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 41451) {
    throw 'AirSim RPC port 41451 is already occupied.'
}
New-Item -ItemType Directory -Force $Output | Out-Null
$Output = (Resolve-Path -LiteralPath $Output).Path
$count = if ($Mode -eq 'Smoke3') { 3 } else { 1 }
$settings = Join-Path $PSScriptRoot "settings-$count.json"
if ($Mode -eq 'Swarm') { $settings = Join-Path $PSScriptRoot 'settings-search.json' }
if ($PlanPath) {
    if ($Mode -ne 'Swarm') { throw 'A supplied plan requires Swarm mode.' }
    & $Python -I "$PSScriptRoot\accept_plan.py" $PlanPath "$Output\plan.json"
    if ($LASTEXITCODE) { throw 'Plan is incompatible with the fixed three-drone Blocks test.' }
} elseif ($Mode -in 'Route','Swarm') {
    & $Python -I "$PSScriptRoot\plan.py" --output $Output
    if ($LASTEXITCODE) { throw 'Offline planning failed.' }
}
$process = Start-Process -WindowStyle Hidden -PassThru -FilePath $BlocksExe -WorkingDirectory (Split-Path $BlocksExe) -ArgumentList @(
    "-settings=`"$settings`"", '-unattended', '-windowed', '-ResX=960', '-ResY=540', "-abslog=`"$Output\Blocks-$Mode.log`""
)
try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 90; $attempt++) {
        if ($process.HasExited) { throw "Blocks exited early ($($process.ExitCode))." }
        if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 41451) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (!$ready) { throw 'Blocks RPC did not start within 90 seconds.' }
    if ($Mode -eq 'Swarm') {
        & $Python -I "$PSScriptRoot\swarm.py" $Output --profile $Profile
    } elseif ($Mode -eq 'Route') {
        & $Python -I "$PSScriptRoot\fly.py" "$Output\plan.json" "$Output\trace.csv"
    } else {
        & $Python -I "$PSScriptRoot\smoke.py" $count
    }
    if ($LASTEXITCODE) { throw "Baseline failed in mode $Mode. Check $Output." }
} finally {
    if (!$process.HasExited) { Stop-Process -Id $process.Id }
    [void]$process.WaitForExit(10000)
}



