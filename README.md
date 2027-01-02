# nano-leaf-web-gui

A Nanoleaf app that actually reacts to sound in real time. It listens to what Windows is playing, not to a microphone, and you control it from a page in your browser.

![The Sound page](docs/panel.png)

- **Sound page:** 11 effects that follow the music, plus Auto, which picks one to suit it
- **Effects page:** 11 moving and 8 still effects that ignore sound. You can paint every light yourself, or freeze a moving effect
- 85 palettes, your own color mix, a random one, or colors taken from a picture or the current album cover
- Your own presets on each page: save an effect with its colors and tuning, and switch with a click or the keys 1 to 9
- Follows kicks, snares, hi-hats and tempo
- Adjustable light delay for Bluetooth headphones
- Runs only on your PC and home network, with no cloud and no AI
- One small program that needs about 5 MB of memory

## Install

You need 64-bit Windows 10 or 11 and a Nanoleaf light with **Connect to API** in its settings in the Nanoleaf app. It was built and tested on Windows 11 with the Matter Smart Multicolor Floor Lamp (NL72K4). [Other lights that should work](guide.md#lights-that-should-work)

1. Click **Code**, then **Download ZIP**, and extract it.
2. Double-click `Start lamp.bat`. The panel opens at http://127.0.0.1:47824/.
3. Press **Find my light**, then tap **Connect to API** in the Nanoleaf app.

There is nothing else to install. Windows may warn you the first time, because the program isn't signed by a company. If you'd rather not trust the finished program, you can [build it yourself](docs/how-it-works.md#building-it) from the code here.

Want an AI agent to install it for you? Give it [guide.md](guide.md). It can also update an older version.

## Use

- Double-click `Start lamp.bat` whenever you want the panel.
- **Sound** and **Effects** at the top change the page, and the lamp changes with it.
- **Turn off** switches the lamp itself off, and **Turn on** goes on where it was. The button on the lamp's cable does the same.
- The show keeps running when you close the browser tab. **Quit** ends it and puts your scene back. After you press **Stop** and close the page, it quits by itself within about 10 minutes.
- To line the light up with the sound, use **Test delay** under Tuning. Bluetooth headphones usually need it.
- The Nanoleaf app can stay closed. Turn off Orchestrator in Nanoleaf Desktop, because both would control the light.

Several effects flash. If that bothers anyone watching, raise **Smoothness** or pick Aurora.

## More

- [How it works, adding effects and building it](docs/how-it-works.md)
- [The older Python version](old-python/README.md)
- `lamp.json` holds your light's access key. Keep it private.

Inspired by [Scott Lawson's LED strip](https://github.com/scottlawsonbc/audio-reactive-led-strip), [LedFx](https://github.com/LedFx/LedFx) and [beatviewer](https://github.com/ychalier/beatviewer/wiki/Beat-Tracking). Color blending uses [OKLab](https://bottosson.github.io/posts/oklab/). Not affiliated with Nanoleaf.
