# Builds lamp-control.exe from the code in src and web, and puts it in this folder.
# It needs Rust (https://www.rust-lang.org/) and Microsoft's C++ build tools, but nothing else from the internet.
$rust = Join-Path $env:USERPROFILE 'rust-1.100.1'
if (Test-Path $rust) {
    $env:PATH = "$rust\bin;$env:PATH"
    $env:CARGO_HOME = "$rust\home"
}
$env:CARGO_NET_OFFLINE = 'true'
Push-Location $PSScriptRoot
cargo build --release
$built = $LASTEXITCODE -eq 0
Pop-Location
if (-not $built) { exit 1 }
try { Copy-Item "$PSScriptRoot\target\release\lamp-control.exe" $PSScriptRoot -Force -ErrorAction Stop }
catch { Write-Output 'PROBLEM: lamp-control.exe is in use. Press Quit on the page, then run this again.'; exit 1 }
Write-Output 'OK: lamp-control.exe is ready.'
