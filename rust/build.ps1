# Builds lamp-control.exe and puts it in the project folder, where "Start lamp.bat" finds it.
$rust = Join-Path $env:USERPROFILE 'rust-1.100.1'
if (Test-Path $rust) {
    $env:PATH = "$rust\bin;$env:PATH"
    $env:CARGO_HOME = "$rust\home"
}
$env:CARGO_NET_OFFLINE = 'true'  # it needs nothing from the internet
Push-Location $PSScriptRoot
cargo build --release
$built = $LASTEXITCODE -eq 0
Pop-Location
if (-not $built) { exit 1 }
try { Copy-Item "$PSScriptRoot\target\release\lamp-control.exe" "$PSScriptRoot\.." -Force -ErrorAction Stop }
catch { Write-Output 'PROBLEM: lamp-control.exe is in use. Press Quit on the page, then run this again.'; exit 1 }
Write-Output 'OK: lamp-control.exe is in the project folder.'
