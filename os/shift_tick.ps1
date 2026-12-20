# What Task Scheduler runs on Windows: nothing happens unless a finished run is waiting.
param([string]$Station, [string]$Runs, [string]$Python)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Station
& $Python "$here\quiet_check.py" $Station $Runs 2>> "$Station\tick.log" | Out-Null
if ($LASTEXITCODE -eq 1) { exit 0 }                                         # nothing to do: stay quiet
if ($LASTEXITCODE -ne 0) {                                                  # never mistake a broken check for a quiet shift
  Add-Content "$Station\tick.log" "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') the quiet check itself failed; see above"
  exit 1
}
& $Python "$here\stand_in_agent.py" $Station $Runs "Check every finished attempt that has no answer yet." *>> "$Station\tick.log"
