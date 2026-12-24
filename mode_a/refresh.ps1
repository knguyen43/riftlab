param([string]$EventKey)
$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$events = Get-Content -LiteralPath "$PSScriptRoot/data/events.json" -Raw | ConvertFrom-Json
foreach ($event in $events) {
    if ($EventKey -and $event.key -ne $EventKey) { continue }
    if ($event.source -notmatch '^https://playriftbound\.com/en-US/events/[0-9]+$') { continue }
    (Invoke-WebRequest -UseBasicParsing -Uri $event.source).Content | python "$PSScriptRoot/aggregate.py" $event.key
    if ($LASTEXITCODE -ne 0) { throw "Could not verify $($event.key)" }
}
if (-not $EventKey -or $EventKey -eq 'vegas_lists') {
    $url = 'https://playriftbound.com/en-us/news/announcements/best-ofs-for-the-north-american-championship/'
    (Invoke-WebRequest -UseBasicParsing -Uri $url).Content | python "$PSScriptRoot/seeds.py"
    if ($LASTEXITCODE -ne 0) { throw "Could not verify Best-Ofs tables" }
}
