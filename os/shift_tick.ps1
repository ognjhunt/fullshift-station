# What Task Scheduler runs on Windows: nothing happens unless a finished run is waiting.
param([string]$Station, [string]$Runs, [string]$Python)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Station
& $Python "$here\quiet_check.py" $Station $Runs | Out-Null
if ($LASTEXITCODE -ne 0) { exit 0 }
& $Python "$here\stand_in_agent.py" $Station $Runs "Check every finished attempt that has no answer yet." *>> "$Station\tick.log"
