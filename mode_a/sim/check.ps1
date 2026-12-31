param([int]$Compare = 8, [int]$Stress = 1000, [switch]$TrainSmoke, [switch]$Sweep)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$oldPath = $env:Path
$oldRust = $env:RUSTUP_HOME
$oldCargo = $env:CARGO_HOME
Push-Location $root
try {
    if (Test-Path "$root/.tools/cargo/bin/cargo.exe") {
        $env:CARGO_HOME = "$root/.tools/cargo"
        $env:RUSTUP_HOME = "$root/.tools/rustup"
        $env:Path = "$env:CARGO_HOME/bin;$env:Path"
    }
    if ($Compare -lt 1 -or $Stress -lt 1) { throw "Expected positive game counts" }
    $manifest = "$PSScriptRoot/Cargo.toml"
    cargo build --manifest-path $manifest --release
    if ($LASTEXITCODE) { throw "Failed build" }
    cargo test --manifest-path $manifest --release --quiet
    if ($LASTEXITCODE) { throw "Failed native tests" }
    if ($Sweep) {
        cargo test --manifest-path $manifest --release --lib mixed_ability_reserve_cross_product -- --ignored --nocapture
        if ($LASTEXITCODE) { throw "Failed synthetic reserve sweep" }
        cargo test --manifest-path $manifest --release --lib short_deck_sweep -- --ignored --nocapture
        if ($LASTEXITCODE) { throw "Failed short-deck sweep" }
        cargo test --manifest-path $manifest --release --lib extended_seeded_chain_oracles -- --ignored --nocapture
        if ($LASTEXITCODE) { throw "Failed rules interaction oracle" }
        & "$PSScriptRoot/fuzz.ps1" -Seed 93000000
    }
    cargo run --manifest-path $manifest --release --bin stress -- $Stress
    if ($LASTEXITCODE) { throw "Failed stress test" }
    python -m unittest mode_a.sim.test_verify
    if ($LASTEXITCODE) { throw "Failed replacement order regression" }
    python -m mode_a.sim.verify $Compare
    if ($LASTEXITCODE) { throw "Failed comparison" }
    if ($TrainSmoke) {
        python -m mode_a.sim.smoke
        if ($LASTEXITCODE) { throw "Failed training smoke test" }
    }
} finally {
    Pop-Location
    $env:Path = $oldPath
    $env:RUSTUP_HOME = $oldRust
    $env:CARGO_HOME = $oldCargo
}
