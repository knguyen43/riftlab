# Runs offline against the local Rust simulator. Each ordinary invocation
# picks a fresh starting seed. Pass -Seed to reproduce a complete campaign.
[CmdletBinding(DefaultParameterSetName = 'Run')]
param(
    [Parameter(ParameterSetName = 'Run')]
    [uint64]$Seed = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(),
    [Parameter(ParameterSetName = 'Run')]
    [ValidateRange(1, 2147483647)][int]$Games = 1682,
    [Parameter(ParameterSetName = 'Run')]
    [ValidateRange(0, 2147483647)][int]$Branches = 6,
    [Parameter(ParameterSetName = 'Run')]
    [ValidateRange(1, 2147483647)][int]$Depth = 48,
    [Parameter(ParameterSetName = 'Replay', Mandatory)]
    [string]$Replay
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$oldPath = $env:Path
$oldRust = $env:RUSTUP_HOME
$oldCargo = $env:CARGO_HOME
if ($PSCmdlet.ParameterSetName -eq 'Replay') {
    $options = @('--replay', (Resolve-Path -LiteralPath $Replay).Path)
} else {
    $options = @('--seed', "$Seed", '--games', "$Games", '--branches', "$Branches", '--depth', "$Depth")
}
Push-Location $PSScriptRoot
try {
    if (Test-Path "$root/.tools/cargo/bin/cargo.exe") {
        $env:CARGO_HOME = "$root/.tools/cargo"
        $env:RUSTUP_HOME = "$root/.tools/rustup"
        $env:Path = "$env:CARGO_HOME/bin;$env:Path"
    }
    cargo run --offline --locked --release --bin rules-fuzz -- @options
    if ($LASTEXITCODE) { throw "Rules fuzzing stopped with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
    $env:Path = $oldPath
    $env:RUSTUP_HOME = $oldRust
    $env:CARGO_HOME = $oldCargo
}
