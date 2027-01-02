# How it works

1. **Sound:** WASAPI loopback hands over the default output's sound every 10 ms.
2. **Analysis**, 100 times a second:
   - A 4096-sample FFT, weighted towards the newest sound, is grouped into 36 bands spaced like human hearing.
   - Levels adjust themselves, so quiet and loud songs both fill the range.
   - Kicks, snares and hi-hats are sudden rises in their bands that stand out from the last second (spectral flux).
   - The tempo comes from autocorrelation over six seconds, and a clock stays in step with the beat.
3. **Light**, 30 times a second: the effect draws the lamp, with palette blends calculated in the OKLab color space.
4. **Lamp:** frames go straight to the light over the local network by UDP, port 60222. Pairing, scenes and on/off use HTTP on port 16021. The show asks the light every 3 seconds if it was switched off or given another scene, so its own button and the Nanoleaf app keep working. This is the [Nanoleaf Matter WiFi Essentials Open API](https://nanoleaf.atlassian.net/wiki/spaces/nlapid/pages/2296381472/Nanoleaf+Matter+WiFi+Essentials+Open+API+Documentation).

On a simulated drum, the light command goes out about 40 ms after the hit with no delay set.

The panel only answers this PC, and only its own page. The light's access key is saved in `lamp.json`, your choices in `settings.json` and your presets in `presets.json`. Git ignores all three.

## Memory

The program takes about 26 MB on the Effects page and 35 MB on the Sound page. Three things keep it there, and `tests/test_memory.py` checks the first two:

- numpy's matrix library sets aside about 30 MB for each processor core when it loads. `lightshow/__init__.py` limits it to one, and the few matrix products use `np.einsum`, which doesn't need it at all. So avoid `@`, `np.dot` and `np.linalg` here.
- The part that reads the current song and its cover only loads once the Sound page is used.
- When the show is stopped or failed and no page is open, the program quits after 10 minutes.

## Effects that follow sound

| Effect | What it does |
| --- | --- |
| Auto | Changes effect to suit the music, on a beat |
| Pulse | The whole lamp hits with the beat |
| Fusion | Live spectrum, a flash on the kick and a crest that runs up the lamp |
| Spectrum | Bass at the bottom, treble at the top, with an afterglow |
| Level | Fills up with loudness, with a falling peak marker |
| Burst | Bursts out from the middle |
| Ripple | Kicks shoot up, snares fall down |
| Flow | Sound rises up the lamp like smoke, colored by its pitch |
| Fire | Flames that the bass feeds |
| Sparks | Hi-hats glitter over a bass glow |
| Bounce | A ball that lands on every beat, in time with the tempo |
| Aurora | Slow curtains of color for calm music |

## Effects without sound

![The Effects page](effects.png)

While the Effects page is in use, the program doesn't open the sound output at all, so these also work with no speakers connected. The page has its own settings and presets.

| Effect | What it does |
| --- | --- |
| Waves | Soft waves of light roll up the lamp |
| Stream | The colors stream up the lamp |
| Breathe | Swells and dims like slow breathing |
| Fade | The whole lamp drifts from color to color |
| Northern lights | Slow curtains of light |
| Lava | Blobs rise, sink and melt together |
| Tide | Light rises and sinks like the sea |
| Fireplace | Flames that burn by themselves |
| Comet | A comet climbs with a glowing tail |
| Stars | Stars fade in and out |
| Rain | Drops fall and splash at the bottom |

These stand still:

| Effect | What it does |
| --- | --- |
| Painted | Paint every light yourself, by dragging over the strip or the lamp picture |
| Steady | Your colors blended along the lamp |
| Blocks | Your colors in solid bands. Color spread sets how many |
| Horizon | Bright at the bottom, dark at the top |
| Crown | Bright at the top, like a reading light |
| Halo | Bright in the middle, dark at the ends |
| Two ends | Light at the top and bottom only |
| Beads | Small lights with dark gaps |

![Painting the lamp](painted.png)

**Freeze this moment** turns what the lamp shows right now into a painting, so any moving effect can stand still.

**From a picture** shrinks the picture in your browser and sends only that small copy to the program on your PC. Nothing goes online.

## Adding an effect

Write a class in `lightshow/effects.py` with a `name`, a `hint` and a `draw` method that returns one color per LED, then add it to `EFFECTS`. For one without sound, use `lightshow/scenes.py` and `SCENES`. The panel picks it up and draws its preview by itself.

## The Rust version

The same program in Rust is in [rust](../rust/README.md). It takes a tenth of the memory and needs no Python.

## Without the panel

The Python environment is in `%USERPROFILE%\lamp-audio-venv`. In PowerShell, from the project folder:

```powershell
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m lightshow run --mode fusion --palette sunset
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m lightshow check
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m lightshow lamp
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m lightshow --help
```

http://127.0.0.1:47824/status gives a short summary of the running show as JSON.

## Tests

```powershell
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m unittest
```

They use a made-up drum loop and a simulated lamp, so nothing lights up.
