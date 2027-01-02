# Install guide for an AI agent (in case you are a lazy bum like everyone lately)

You are helping a person install a light show on their Windows PC. It makes their Nanoleaf light react to the music the PC plays. The person may not be technical. You run the commands, and they do the few steps only a person can do.

The light show itself uses no AI. Once it is installed, the person doesn't need you, OpenCode or Ollama to run it.

## Rules

- Do the steps in order. Run one command at a time and read its output before you go on.
- Copy the commands exactly. They work in PowerShell, Command Prompt and Git Bash.
- If the output isn't what the step says, go to [Problems](#problems). Don't invent a fix.
- There is nothing to install besides the download. It doesn't need Python or administrator rights.
- Ask the person one thing at a time, in short, plain sentences, and wait for the answer.
- Don't open, print or send `lamp.json`. It holds the light's access key.
- Don't change the program.
- Don't turn off any Windows protection for it.

## Step 1: Ask two questions

1. "Which Nanoleaf light do you have?" Compare it with [the list](#lights-that-should-work).
2. "Does it already work in the Nanoleaf app, on the same home network as this PC?" If not, they need to set it up in the Nanoleaf app first.

Stop and explain if the light can't work with this.

### Lights that should work

The light needs firmware newer than 3.0.10 and a **Connect to API** button in its settings in the Nanoleaf app. Nanoleaf lists these models:

| Light | Model |
| --- | --- |
| Matter Smart Multicolor Floor Lamp | NL72K4 (tested) |
| Essentials Indoor Lightstrip | NL72K3 |
| Essentials Indoor HD Lightstrip | NL72K1 |
| Rope Lights | NL72K6 |
| Essentials Holiday String Lights | NL71K1, NL71K2 |
| Essentials Outdoor String Lights | NL73K1 |
| Essentials Permanent Outdoor Lights | NL73K3 |
| Essentials WiFi A19 bulb | NL75K1 |

A name like `Nanoleaf IML 123` in the app is the light's own name, not its model.

Only the floor lamp has been tested. Wall panels (Shapes, Canvas, Elements, Lines, Light Panels) and lights that connect by Thread or Bluetooth are not supported.

## Step 2: Check the PC

```
powershell.exe -NoProfile -Command "[Environment]::OSVersion.VersionString; [Environment]::Is64BitOperatingSystem"
```

Expected: `Microsoft Windows NT 10.0` and more numbers, then `True`. This is right for Windows 10 and 11. On a Mac or Linux PC, stop: the light show only works on Windows.

## Step 3: Download

```
powershell.exe -NoProfile -Command "Test-Path ~\nano-leaf-web-gui"
```

If it says `True`, it was downloaded before, so [update it](#if-it-was-downloaded-before). If it says `False`, run:

```
powershell.exe -NoProfile -Command "cd ~; Invoke-WebRequest -UseBasicParsing https://github.com/dolordolo/nano-leaf-web-gui/archive/refs/heads/main.zip -OutFile nano-leaf.zip; Expand-Archive nano-leaf.zip . -Force; Rename-Item nano-leaf-web-gui-main nano-leaf-web-gui; Remove-Item nano-leaf.zip; Test-Path '~\nano-leaf-web-gui\lamp-control.exe'"
```

Expected: `True`. Go to step 4.

### If it was downloaded before

This gets the newest version and keeps the pairing, settings and presets. It also works for the older version that needed Python. First close the light show, because it would keep using the old version:

```
powershell.exe -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -Method Post -ContentType application/json -Body '{}' http://127.0.0.1:47824/quit | Out-Null; Start-Sleep 3; 'closed' } catch { 'not running' }"
```

Expected: `closed` or `not running`. Then update:

```
powershell.exe -NoProfile -Command "Set-Variable ErrorActionPreference Stop; cd ~; Invoke-WebRequest -UseBasicParsing https://github.com/dolordolo/nano-leaf-web-gui/archive/refs/heads/main.zip -OutFile nano-leaf.zip; Expand-Archive nano-leaf.zip . -Force; Copy-Item nano-leaf-web-gui-main\* nano-leaf-web-gui -Recurse -Force; Remove-Item nano-leaf-web-gui-main -Recurse -Force; Remove-Item nano-leaf.zip; Remove-Item nano-leaf-web-gui\lightshow, nano-leaf-web-gui\install.ps1, nano-leaf-web-gui\requirements.txt, nano-leaf-web-gui\tests\test_panel.py, nano-leaf-web-gui\tests\test_analysis.py, nano-leaf-web-gui\tests\test_effects.py -Recurse -Force -ErrorAction SilentlyContinue; 'OK: updated'"
```

Expected: `OK: updated`. Then check if the older version left its Python packages behind:

```
powershell.exe -NoProfile -Command "Test-Path ~\lamp-audio-venv"
```

If it says `True`, ask: "The new version doesn't need Python any more. Can I delete the old version's Python packages? They are in the folder lamp-audio-venv in your user folder." Only after a yes, and if they don't use the version in `old-python`, run:

```
powershell.exe -NoProfile -Command "Remove-Item ~\lamp-audio-venv -Recurse -Force; Test-Path ~\lamp-audio-venv"
```

Expected: `False`. Leave Python itself alone, because other programs may use it. Go to step 4.

## Step 4: Start

```
powershell.exe -NoProfile -Command "cd ~\nano-leaf-web-gui; Start-Process .\lamp-control.exe; Start-Sleep 6; (Invoke-WebRequest -UseBasicParsing http://127.0.0.1:47824/status).Content"
```

Expected: the control panel opens in the browser, and you see `"state": "unpaired"`. If it says `"state": "running"`, the light is already paired, so go to step 6.

## Step 5: Pair the light

Only the person can do this. Tell them:

> 1. Open the Nanoleaf app on your phone or PC, open your light, and go to its settings. Find **Connect to API**, but don't tap it yet.
> 2. In the browser page that just opened, press **Find my light**.
> 3. Now tap **Connect to API** in the Nanoleaf app.
> 4. Tell me when the page says your light is following the music, or if it shows something else.

Then check:

```
powershell.exe -NoProfile -Command "(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:47824/status).Content"
```

Expected: `"state": "running"` and the light's name.

## Step 6: Test it with music

Ask the person to play a song on the PC, then run the status command from step 5 again.

Expected: `"music_playing": true`. `listening_to` should be the headphones or speakers they hear the music from.

Ask: "Is the light moving with the music?" If yes, tell them:

- Pick effects and colors on the page.
- With Bluetooth headphones, press **Test delay** under Tuning to line the light up with the sound.
- Several effects flash. **Smoothness** softens them.

## Step 7: Finish

Ask: "Do you want a desktop shortcut?" If yes:

```
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "& ~\nano-leaf-web-gui\shortcut.ps1"
```

Expected: `OK: "Lamp control" is on the desktop.` A shortcut from an older version keeps working too.

Then tell them:

- To start it later, double-click **Lamp control** on the desktop, or `Start lamp.bat` in the `nano-leaf-web-gui` folder in their user folder. It doesn't start with Windows by itself.
- Closing the browser tab doesn't stop the light show. **Quit** on the page does, and it puts the light back to its normal scene. Ten minutes after the show was stopped and the page closed, the program quits by itself.
- The Nanoleaf app can stay closed. If they use Nanoleaf Desktop, Orchestrator should be off.

You're done. Say what you installed: the `nano-leaf-web-gui` folder in their user folder, and the shortcut if they wanted one.

## Problems

| What you see | What to do |
| --- | --- |
| Can't connect to `127.0.0.1:47824` | Wait 10 seconds and run the status command again. If it still fails, repeat step 4 once |
| The program doesn't start, or Windows says it was blocked | The program isn't signed by a company, and some protection programs block that. Tell the person what the message says and let them decide. If it is Smart App Control, it can't make an exception, so stop here |
| "No Nanoleaf light answered" | The PC and the light must be on the same home network, not a guest network. Turn off any VPN, check that the light has power, then press **Find my light** again |
| "The lamp never opened its pairing window" | Press **Find my light** first, then tap **Connect to API** within two minutes |
| No **Connect to API** button | Update the light's firmware in the Nanoleaf app. If the button still isn't there, this light isn't supported |
| "Couldn't find the lamp" | Check that the light has power and is on the same network, then press **Start** on the page |
| `"music_playing": false` while a song plays | `listening_to` shows which output it follows. In Windows sound settings, pick the output they are using, then wait 10 seconds |
| "The lamp was switched to ..." | Someone picked a scene in the Nanoleaf app. Press **Start** on the page |
| "'dict' object has no attribute 'startswith'" | This is an old version. [Update it](#if-it-was-downloaded-before), then do step 4. The light doesn't need pairing again |
| `"state": "off"` | The light was switched off. Press **Turn on** on the page, or the button on the light's cable |
| Anything else, or the light stays dark or looks wrong | Run the [command below](#what-the-light-answers). Tell the person exactly what the message and the command say, and suggest they send both to whoever gave them this guide |

### What the light answers

```
powershell.exe -NoProfile -Command "cd ~\nano-leaf-web-gui; .\lamp-control.exe lamp | Out-String"
```

It shows the light's model, firmware, LED count and scene. It changes nothing, and it leaves out the access key, the serial number and the network address, so the text is safe to send.

## Remove it

Only if the person asks. They press **Quit** on the page first. Then delete the `nano-leaf-web-gui` folder in their user folder and the **Lamp control** shortcut. If there is a `lamp-audio-venv` folder from an older version, delete that too. Ask before you delete anything.
