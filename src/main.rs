//! Make a Nanoleaf Matter Wi-Fi light react to whatever Windows is playing.
#![windows_subsystem = "windows"]
use std::io::Write;
use std::path::PathBuf;
use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::sleep;
use std::time::{Duration, Instant};

use lightshow::analysis::Analyser;
use lightshow::audio::Recorder;
use lightshow::json::Json;
use lightshow::server::{PORT, Panel};
use lightshow::settings::{LIMITS, Settings};
use lightshow::show::{Files, Show, State};
use lightshow::{lamp, lock, windows};

const HELP: &str = "Make a Nanoleaf Matter Wi-Fi light react to whatever Windows is playing.

  lamp-control              open the control panel in the browser
  lamp-control run          light show without the panel, Ctrl+C to stop
  lamp-control pair         get an access key without the panel
  lamp-control check        show what the PC audio looks like, no lamp needed
  lamp-control lamp         show what the lamp answers, safe to send to someone who helps

  --mode NAME, --palette NAME, --sensitivity 0.4 to 2, --brightness 0.05 to 1, --delay MS
  --fps N           light updates per second, 30 if you don't say
  --leds N          override the LED count the lamp reports
  --seconds N       stop after this long
  --folder PATH     where lamp.json, settings.json and presets.json are, next to the program if you don't say
  --port N          where the control panel is, 47824 if you don't say
  --no-browser      don't open the control panel page

PowerShell only waits for these commands if you add | Out-Host at the end.";
const PATIENCE: f64 = 600.0; // the panel quits this many seconds after the show was stopped and the last page closed

static INTERRUPTED: AtomicBool = AtomicBool::new(false);

extern "system" fn interrupt(_: u32) -> i32 {
    INTERRUPTED.store(true, Ordering::Relaxed);
    sleep(Duration::from_secs(4)); // Windows ends the program when this returns, and the lamp should get its scene back first
    1
}

struct Options {
    command: String,
    typed: Vec<(String, Json)>,
    fps: f64,
    leds: Option<usize>,
    seconds: Option<f64>,
    folder: PathBuf,
    browser: bool,
    port: u16,
    patience: f64,
}

/// Prints a line, unless there is nowhere to print to.
fn say(text: impl std::fmt::Display) {
    let mut out = std::io::stdout();
    let _ = writeln!(out, "{text}").and_then(|_| out.flush());
}

fn read_options(mut args: impl Iterator<Item = String>) -> Result<Options, String> {
    let beside = std::env::current_exe().ok().and_then(|p| Some(p.parent()?.to_path_buf()));
    let mut options = Options {
        command: String::new(),
        typed: vec![],
        fps: 30.0,
        leds: None,
        seconds: None,
        folder: beside.unwrap_or_default(),
        browser: true,
        port: PORT,
        patience: PATIENCE,
    };
    while let Some(arg) = args.next() {
        if arg == "--no-browser" {
            options.browser = false;
            continue;
        }
        let Some(key) = arg.strip_prefix("--") else {
            if !["gui", "run", "pair", "check", "lamp"].contains(&arg.as_str()) || !options.command.is_empty() {
                return Err(format!("There is no command {arg}."));
            }
            options.command = arg;
            continue;
        };
        let value = args.next().ok_or(format!("{arg} needs a value, or doesn't exist."))?;
        let number = || value.parse::<f64>().ok().filter(|n| n.is_finite()).ok_or(format!("{arg} needs a number."));
        match key {
            "mode" | "palette" => {
                let page = lightshow::settings::Page::Sound;
                let known = if key == "mode" { page.mode(&value) } else { page.palette(&value) };
                options.typed.push((key.into(), known.ok_or(format!("There is no {key} {value}."))?.into()));
            }
            "sensitivity" | "brightness" | "delay" if LIMITS.iter().any(|l| l.0 == key) => options.typed.push((key.into(), number()?.into())),
            "fps" => options.fps = number()?.clamp(1.0, 240.0),
            "leds" => options.leds = Some(number()?.clamp(1.0, 5000.0) as usize),
            "seconds" => options.seconds = Some(number()?),
            "folder" => options.folder = value.into(),
            "port" => options.port = number()? as u16,
            #[cfg(feature = "testing")]
            "patience" => options.patience = number()?,
            _ => return Err(format!("There is no option {arg}.")),
        }
    }
    Ok(options)
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let talks = args.iter().any(|a| !a.starts_with("--") && a != "gui") || args.iter().any(|a| a == "--help");
    if talks {
        windows::use_console(interrupt);
    }
    if args.iter().any(|a| a == "--help" || a == "-h") {
        say(HELP);
        return ExitCode::SUCCESS;
    }
    let result = read_options(args.into_iter()).and_then(|options| {
        let files = Files(options.folder.clone());
        let mut settings = Settings::default();
        settings.merge(&files.read(Files::SETTINGS));
        settings.merge(&Json::Object(options.typed.clone()));
        if !options.command.is_empty() && options.command != "gui" {
            settings.page = lightshow::settings::Page::Sound;
        }
        match options.command.as_str() {
            "run" | "pair" => run(&options, files, settings),
            "check" => check(&options, &settings),
            "lamp" => lamp::report(&files.read(Files::LAMP)).map(|answer| say(answer.pretty())).map_err(|e| e.to_string()),
            _ => gui(&options, files, settings),
        }
    });
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(text) => {
            say(text);
            ExitCode::FAILURE
        }
    }
}

fn gui(options: &Options, files: Files, settings: Settings) -> Result<(), String> {
    let show = Show::new(files, settings, options.fps, options.leds);
    let Ok(panel) = Panel::open(show.clone(), options.port) else {
        let address = format!("http://127.0.0.1:{}/", options.port);
        say(format!("It is already running: {address}"));
        if options.browser {
            windows::open_page(&address);
        }
        return Ok(());
    };
    show.start();
    let address = format!("http://127.0.0.1:{}/", panel.port());
    say(format!("Control panel: {address}"));
    if options.browser {
        windows::open_page(&address);
    }
    panel.wait(Duration::from_secs_f64(options.patience.max(0.0)));
    show.stop();
    Ok(())
}

fn run(options: &Options, files: Files, settings: Settings) -> Result<(), String> {
    let show = Show::new(files, settings, options.fps, options.leds);
    if options.command == "pair" {
        say("In the Nanoleaf app, open the lamp's settings and tap Connect to API.");
        show.pair();
    } else {
        show.start();
    }
    while matches!(show.state(), State::Starting | State::Pairing) && !INTERRUPTED.load(Ordering::Relaxed) {
        sleep(Duration::from_millis(50));
    }
    let begin = Instant::now();
    if show.state() == State::Running {
        let now = lock(&show.now);
        say(format!("{} is listening to {}. Press Ctrl+C to stop.", now.lamp, now.output));
    }
    let over = || options.seconds.is_some_and(|s| begin.elapsed().as_secs_f64() > s) || INTERRUPTED.load(Ordering::Relaxed);
    while matches!(show.state(), State::Running | State::Off) && !over() {
        sleep(Duration::from_millis(100));
    }
    show.stop();
    let now = lock(&show.now);
    match (now.state, now.message.as_str()) {
        (State::Unpaired, "") => Err("Not paired yet. Run: lamp-control pair".into()),
        (_, "") => {
            say(format!("Stopped after {} frames and {} beats.", show.frames.load(Ordering::Relaxed), show.beats.load(Ordering::Relaxed)));
            Ok(())
        }
        (_, message) => Err(message.into()),
    }
}

fn check(options: &Options, settings: &Settings) -> Result<(), String> {
    let mut recorder = Recorder::open().ok_or("Windows has no sound output right now. Connect headphones or speakers.")?;
    say(format!("Listening to: {} ({} Hz)", recorder.name, recorder.rate));
    let (mut analyser, begin, mut shown) = (Analyser::new(recorder.rate), Instant::now(), 0);
    analyser.sensitivity = settings.sound.sensitivity;
    while begin.elapsed().as_secs_f64() < options.seconds.unwrap_or(5.0) && !INTERRUPTED.load(Ordering::Relaxed) {
        sleep(Duration::from_secs_f64(1.0 / options.fps));
        recorder.windows(Instant::now(), |window| analyser.step(window));
        if begin.elapsed() > Duration::from_millis(250) * shown {
            shown += 1;
            let heard = &analyser.heard;
            let bars = ["bass", "mid", "high"].iter().zip(heard.levels).map(|(name, v)| format!("{name} {:<12}", "#".repeat((v * 12.0) as usize)));
            say(format!("{}  kicks {}  {:.0} bpm", bars.collect::<Vec<_>>().join("  "), heard.kick.count, heard.bpm));
        }
    }
    Ok(())
}
