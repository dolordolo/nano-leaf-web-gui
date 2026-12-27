# nano-leaf-web-gui

Makes a Nanoleaf Matter Wi-Fi light react to whatever Windows is playing, with a control panel in the browser. It listens to the PC's sound output directly, so it needs no microphone and room noise doesn't matter.

![The control panel](docs/panel.png)

Built for the Nanoleaf Matter Smart Multicolor Floor Lamp (NL72K4, 24 LEDs). Other lights that support the [Nanoleaf Matter WiFi Essentials Open API](https://nanoleaf.atlassian.net/wiki/spaces/nlapid/pages/2296381472/Nanoleaf+Matter+WiFi+Essentials+Open+API+Documentation) should work too, but only this lamp has been tried.

## Start

You need Windows 11 (10 should work too, but is untested) and [Python](https://www.python.org/downloads/) 3.11 or newer.

1. Download or clone this repository.
2. Double-click `Start lamp.bat`. The first start installs the packages, then the panel opens at http://127.0.0.1:47824/.
3. The first time, press **Find my light** in the panel. Then open the lamp's settings in the Nanoleaf app, on a phone or PC, and tap **Connect to API**.

After pairing, the Nanoleaf app can stay closed. The show keeps running when you close the browser tab. **Quit** ends it and puts your scene back. Double-click `Start lamp.bat` again whenever you want the panel.

Turn off Orchestrator in Nanoleaf Desktop while this runs, because both would control the lamp.

## Effects

| Effect | What it does |
| --- | --- |
| Auto | Changes effect to suit the music, on a beat |
| Pulse | The whole lamp hits with the beat |
| Fusion | Spectrum and Pulse in one: live spectrum, a flash on the kick and a crest that runs up the lamp |
| Spectrum | Bass at the bottom, treble at the top, with an afterglow |
| Level | Fills up with loudness, with a falling peak marker |
| Burst | Bursts out from the middle |
| Ripple | Kicks shoot up, snares fall down |
| Flow | Sound rises up the lamp like smoke, colored by its pitch |
| Fire | Flames that the bass feeds |
| Sparks | Hi-hats glitter over a bass glow |
| Bounce | A ball that lands on every beat, in time with the tempo |
| Aurora | Slow curtains of color for calm music |

There are 65 palettes, a mix of up to six colors of your own, and **Album cover**, which takes the colors of the current song's cover.

Several effects flash. If that bothers you or someone watching, raise **Smoothness** and lower **Brightness**, or use Aurora or Flow.

## Light delay

The light should land on the beat you hear. Bluetooth headphones play sound late, so the panel can hold the light back to match. Raise **Light delay** if the light comes before the beat and lower it if it comes after. About 40 ms suited one pair of Bluetooth headphones.

## How it works

1. **Sound:** WASAPI loopback hands over the default output's sound every 10 ms.
2. **Analysis**, 100 times a second:
   - A 4096-sample FFT, weighted towards the newest sound, is grouped into 36 bands spaced like human hearing.
   - Levels adjust themselves, so quiet and loud songs both fill the range.
   - Kicks, snares and hi-hats are found from sudden rises in their bands that stand out from the last second (spectral flux).
   - The tempo comes from autocorrelation over six seconds, and a clock stays in step with the beat.
3. **Light**, 30 times a second: the effect draws the lamp, with palette blends calculated in the OKLab color space.
4. **Lamp:** frames go straight to the lamp over the local network by UDP, port 60222. Pairing and scenes use HTTP on port 16021.

On a simulated drum, the light command goes out about 40 ms after the hit with no delay set.

The panel only answers this PC, and only its own page. The lamp's access key is saved in `lamp.json` and your choices in `settings.json`. Git ignores both. Keep `lamp.json` private, because anyone on your network could control the lamp with it.

## Without the panel

```powershell
python -m lightshow run --mode fusion --palette sunset
python -m lightshow pair --ip 192.168.0.50
python -m lightshow check
python -m lightshow --help
```

`Start lamp.bat` keeps its Python environment in `%USERPROFILE%\lamp-audio-venv`. To use the commands above, run them with `%USERPROFILE%\lamp-audio-venv\Scripts\python.exe`.

## Adding an effect

Write a class in `lightshow/effects.py` with a `name`, a `hint` and a `draw` method that returns one color per LED, then add it to `EFFECTS`. The panel picks it up and draws its preview by itself.

## Tests

```powershell
python -m unittest
```

They use a made-up drum loop and a simulated lamp, so nothing lights up.

## Credits

The ideas come from Scott Lawson's [audio-reactive LED strip](https://github.com/scottlawsonbc/audio-reactive-led-strip) and his [write-up](https://scottlawsonbc.com/post/audio-led), [LedFx](https://github.com/LedFx/LedFx), and [beatviewer's notes on beat tracking](https://github.com/ychalier/beatviewer/wiki/Beat-Tracking). The color blending uses Björn Ottosson's [OKLab](https://bottosson.github.io/posts/oklab/). This project isn't affiliated with Nanoleaf.
