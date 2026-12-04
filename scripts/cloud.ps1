# Wake staging, put it to sleep, or ask how it is, from this PC (docs/operations/cloud-power.md).
#
#   .\scripts\cloud.ps1 wake      awake for 3 hours (or until 18:00 on a weekday, if later)
#   .\scripts\cloud.ps1 wake 6    awake for 6 hours (1, 3, 6 or 12)
#   .\scripts\cloud.ps1 sleep     asleep until the next weekday 08:30
#   .\scripts\cloud.ps1 status    each Render service awake or asleep
#   .\scripts\cloud.ps1 wake 3 production   the same for production (asleep until launch)
#
# It runs .github/workflows/cloud-power.yml through the GitHub CLI, so the Render key never
# needs to be on this PC. A wake takes 10 to 20 minutes; the run link shows its progress.
param(
    [ValidateSet('wake', 'sleep', 'status')][string]$Action = 'status',
    [ValidateSet('1', '3', '6', '12')][string]$Hours = '3',
    [ValidateSet('staging', 'production')][string]$Environment = 'staging'
)
$ErrorActionPreference = 'Stop'
gh workflow run cloud-power.yml --repo tochi-mba/selecta -f "action=$Action" -f "hours=$Hours" -f "environment=$Environment"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Start-Sleep -Seconds 4
$run = gh run list --repo tochi-mba/selecta --workflow cloud-power.yml --event workflow_dispatch `
    --limit 1 --json url,displayTitle | ConvertFrom-Json
Write-Host "Started '$($run[0].displayTitle)': $($run[0].url)"
