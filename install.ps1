# Sets up what the light show needs, for this Windows user only. No admin rights, safe to run again.
# Ends with a line that starts with OK or PROBLEM.
param([switch]$Shortcut)

$venv = Join-Path $env:USERPROFILE 'lamp-audio-venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
$ready = Join-Path $venv 'ready.txt'

function Stop-Setup($text) { Write-Output "PROBLEM: $text"; exit 1 }

function Find-Python {
    foreach ($minor in 13, 12, 14, 15, 11) {
        $places = @("$env:LOCALAPPDATA\Programs\Python\Python3$minor\python.exe",
                    "$env:ProgramFiles\Python3$minor\python.exe", "$env:SystemDrive\Python3$minor\python.exe")
        foreach ($place in $places) { if (Test-Path $place) { return $place } }
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $found = & py "-3.$minor" -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $found) { return $found }
        }
    }
    $any = (Get-Command python -ErrorAction SilentlyContinue).Source
    if ($any) {
        $null = & $any -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>$null
        if ($LASTEXITCODE -eq 0) { return $any }
    }
}

if (-not (Test-Path $venvPython)) {
    $python = Find-Python
    if (-not $python) { Stop-Setup 'Python 3.11 or newer is not installed. Install Python 3.13, then run this again.' }
    Write-Output "Using $python"
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { Stop-Setup "Could not create the Python environment in $venv." }
}
Write-Output 'Installing packages, this can take a minute...'
& $venvPython -m pip install --disable-pip-version-check -q --only-binary :all: -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Stop-Setup 'The packages did not install. Check the internet connection and run this again.' }
Push-Location $PSScriptRoot
& $venvPython -c 'import lightshow.server'
$works = $LASTEXITCODE -eq 0
Pop-Location
if (-not $works) { Stop-Setup 'The packages installed, but the program does not load.' }
Set-Content -Path $ready -Value 'ok'

if ($Shortcut) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Lamp control.lnk'))
    $link.TargetPath = Join-Path $PSScriptRoot 'Start lamp.bat'
    $link.WorkingDirectory = $PSScriptRoot
    $link.WindowStyle = 7
    $link.Save()
    Write-Output 'Added "Lamp control" to the desktop.'
}
Write-Output 'OK: setup is complete.'
