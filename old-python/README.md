# The Python version

This is how the light show began. The program in the main folder does the same with a tenth of the memory and without Python, so use that one. This one stays here because it still works and because other projects use its sound analysis and effects.

It shares the main folder's `lamp.json`, `settings.json` and `presets.json`, so your light stays paired. Press **Quit** in the other version first, because both use the same address.

1. Install [Python](https://www.python.org/downloads/) 3.11 or newer.
2. Double-click `Start lamp.bat` in this folder. The first start sets up the Python packages in `lamp-audio-venv` in your user folder.

To run its tests, in this folder:

```powershell
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m unittest
```
