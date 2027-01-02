"""Make a Nanoleaf Matter Wi-Fi light react to whatever Windows is playing.

  python -m lightshow          open the control panel in the browser
  python -m lightshow run      light show without the panel, Ctrl+C to stop
  python -m lightshow pair     get an access key without the panel
  python -m lightshow check    show what the PC audio looks like, no lamp needed
  python -m lightshow lamp     show what the lamp answers, safe to send to someone who helps
"""
import argparse
import json
import os
import sys
import time

from . import lamp as lamps
from . import settings as store
from .analysis import Analyser
from .audio import Loopback
from .server import PORT, PanelServer
from .show import Show


PATIENCE = 600  # the panel quits this many seconds after the show was stopped and the last page closed


def open_page(address):
    try:
        os.startfile(address)
    except OSError:
        print("Windows has no browser set up. Open that address in any browser.", flush=True)


def gui(args, show_settings):
    address = f"http://127.0.0.1:{PORT}/"
    show = Show(show_settings, args.fps, args.leds)
    try:
        server = PanelServer(show, patience=PATIENCE)
    except OSError:  # the panel is already running, just show it
        open_page(address)
        return
    show.start()
    print(f"Control panel: {address}", flush=True)
    if not args.no_browser:
        open_page(address)
    try:
        server.serve_forever(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        show.close()
        server.server_close()


def run(args, show_settings):
    show = Show(show_settings, args.fps, args.leds)
    if args.command == "pair":
        print("In the Nanoleaf app, open the lamp's settings and tap Connect to API.", flush=True)
        show.pair(args.ip)
    else:
        show.start()
    while show.state in ("starting", "pairing"):
        time.sleep(0.05)
    begin = time.monotonic()
    if show.state == "running":
        print(f"{show.lamp} is listening to {show.output}. Press Ctrl+C to stop.", flush=True)
    try:
        while show.state in ("running", "off") and not (args.seconds and time.monotonic() - begin > args.seconds):
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    show.close()
    if show.state == "unpaired" and not show.message:
        show.message = "Not paired yet. Run: python -m lightshow pair"
    if show.message:
        sys.exit(show.message)
    print(f"Stopped after {show.frames} frames and {show.beats} beats.")


def check(args, show_settings):
    audio = Loopback()
    print(f"Listening to: {audio.name} ({audio.rate} Hz)")
    analyser = Analyser(audio.rate, show_settings["sensitivity"])
    start = time.perf_counter()
    shown = 0
    while (now := time.perf_counter()) - start < (args.seconds or 5):
        time.sleep(1 / args.fps)
        analyser.advance(audio.windows(now))
        if now - start > shown * 0.25:
            shown += 1
            bars = "  ".join(f"{n} {'#' * int(v * 12):<12}" for n, v in zip(("bass", "mid", "high"), analyser.levels))
            print(f"{bars}  kicks {analyser.kick.count}  {analyser.tempo.bpm:.0f} bpm", flush=True)
    audio.close()


def lamp(args, show_settings):
    config = store.read(store.LAMP_FILE)
    if not config.get("ip") or not config.get("token"):
        sys.exit("Not paired yet. Run: python -m lightshow pair")
    try:
        print(json.dumps(lamps.report(config), indent=1))
    except (lamps.Problem, lamps.LampError) as err:
        sys.exit(str(err))
    except Exception as err:  # its text can hold the address or the access key
        sys.exit(f"Couldn't read the lamp: {type(err).__name__}")


def main():
    parser = argparse.ArgumentParser(prog="python -m lightshow", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", default="gui", choices=("gui", "run", "pair", "check", "lamp"))
    parser.add_argument("--ip", help="lamp address, if pairing can't find it by itself")
    parser.add_argument("--mode", choices=sorted(store.CHOICES["mode"]))
    parser.add_argument("--palette", metavar="NAME", choices=sorted(store.CHOICES["palette"]))
    parser.add_argument("--sensitivity", type=float, help="0.4 to 2, higher reacts more")
    parser.add_argument("--brightness", type=float, help="0.05 to 1")
    parser.add_argument("--delay", type=float, help="ms to hold the light back, for Bluetooth headphones")
    parser.add_argument("--fps", type=int, default=30, help="light updates per second")
    parser.add_argument("--leds", type=int, help="override the LED count the lamp reports")
    parser.add_argument("--seconds", type=float, help="stop after this long")
    parser.add_argument("--no-browser", action="store_true", help="don't open the control panel page")
    args = parser.parse_args()
    typed = {key: getattr(args, key) for key in store.DEFAULTS if getattr(args, key, None) is not None}
    if args.command != "gui":
        typed["source"] = "sound"
    {"gui": gui, "run": run, "pair": run, "check": check, "lamp": lamp}[args.command](args, store.load(typed))


if __name__ == "__main__":
    main()
