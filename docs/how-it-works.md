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

The program takes about 2 MB on the Effects page and 4 MB on the Sound page, and up to 30 MB of RAM with the parts of Windows it shares with other programs. It doesn't grow while it runs. The part that reads the current song only starts once the Sound page is used. When the show is stopped or failed and no page is open, the program quits after 10 minutes.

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

## The code

The program is written in Rust, in `src`. It uses no packages from the internet: sound, songs, covers and the web panel go through functions that are part of Windows or written here.

| File | What it does |
| --- | --- |
| `audio.rs`, `analysis.rs` | Records the sound and finds the beat, tempo and spectrum |
| `effects.rs`, `scenes.rs`, `stage.rs` | The effects with and without sound, and what turns them into light |
| `colour.rs`, `palettes.rs` | Color blending and the palettes |
| `show.rs` | The loop that plays, and everything around starting, stopping and on/off |
| `lamp.rs` | Talks to the light |
| `server.rs`, `web/index.html` | The panel. The page is built into the program |
| `song.rs`, `cover.rs`, `windows.rs` | The current song and its cover, from Windows |
| `settings.rs`, `presets.rs`, `json.rs` | What is saved |

The first version was written in Python. It still works and is kept in [old-python](../old-python/README.md).

## Building it

You need [Rust](https://www.rust-lang.org/) 1.100 or newer and Microsoft's C++ build tools. In PowerShell, from the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

That puts a new `lamp-control.exe` in the project folder.

## Adding an effect

Write a type that implements `Effect` in `src/effects.rs` and add it to `SOUND`. For one without sound, use `src/scenes.rs` and `SCENES`. Often a function that gives the color of one LED is enough there. Then build the program. The panel picks the effect up and draws its preview by itself.

## Without the panel

In PowerShell, from the project folder. `| Out-Host` makes PowerShell wait for the program:

```powershell
.\lamp-control.exe run --mode fusion --palette sunset | Out-Host
.\lamp-control.exe check | Out-Host
.\lamp-control.exe lamp | Out-Host
.\lamp-control.exe --help | Out-Host
```

http://127.0.0.1:47824/status gives a short summary of the running show as JSON.

## Tests

They use a made-up drum and a simulated lamp, so nothing lights up. From the project folder:

```powershell
cargo test --release --lib
cargo test --release --lib song -- --ignored
```

The second one asks Windows for the current song 450 times and checks that this takes no memory. It runs alone, because other tests use memory too.

These run the whole program from the outside and compare it with the Python version. They need Python with numpy, which setting up [old-python](../old-python/README.md) gives you:

```powershell
cargo build --release --example draw
cargo build --release --features testing --target-dir target/testing
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m unittest
```
