# Puts "Lamp control" on the desktop.
$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Lamp control.lnk'))
$link.TargetPath = Join-Path $PSScriptRoot 'lamp-control.exe'
$link.WorkingDirectory = $PSScriptRoot
$link.Save()
Write-Output 'OK: "Lamp control" is on the desktop.'
