//! Plays the light show in its own thread.
use std::collections::VecDeque;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crate::analysis::{Analyser, BANDS, SILENCE};
use crate::audio::Recorder;
use crate::json::Json;
use crate::lamp::{self, Answer, Lamp, Trouble, WARM_WHITE};
use crate::lock;
use crate::settings::{Page, Settings};
use crate::song::Song;
use crate::stage::{Stage, delay_test};

/// The files next to the program.
pub struct Files(pub PathBuf);

impl Files {
    pub const LAMP: &str = "lamp.json"; // holds the access key, keep it private
    pub const SETTINGS: &str = "settings.json";
    pub const PRESETS: &str = "presets.json";

    /// What is in it, or an empty object.
    pub fn read(&self, name: &str) -> Json {
        let saved = std::fs::read(self.0.join(name)).ok().and_then(|data| Json::parse(&data));
        saved.filter(|s| s.object().is_some()).unwrap_or(Json::Object(vec![]))
    }

    /// Writes a new file first, so the old one survives if something goes wrong.
    pub fn write(&self, name: &str, values: &Json) -> std::io::Result<()> {
        let (new, file) = (self.0.join(format!("{name}.new")), self.0.join(name));
        std::fs::write(&new, values.pretty())?;
        std::fs::rename(&new, file)
    }
}

/// Something to wait for.
#[derive(Default)]
pub struct Flag(Mutex<bool>, Condvar);

impl Flag {
    pub fn set(&self, up: bool) {
        *lock(&self.0) = up;
        self.1.notify_all();
    }

    pub fn is_up(&self) -> bool {
        *lock(&self.0)
    }

    /// Waits at most this long and returns whether it is up.
    pub fn wait(&self, patience: Duration) -> bool {
        let guard = lock(&self.0);
        let (guard, _) = self.1.wait_timeout_while(guard, patience, |up| !*up).unwrap_or_else(|broken| broken.into_inner());
        *guard
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Stopped,
    Starting,
    Running,
    Off, // the lamp is switched off, and the show waits for it
    Switching,
    Pairing,
    Unpaired,
    Error,
}

impl State {
    pub fn name(self) -> &'static str {
        match self {
            State::Stopped => "stopped",
            State::Starting => "starting",
            State::Running => "running",
            State::Off => "off",
            State::Switching => "switching",
            State::Pairing => "pairing",
            State::Unpaired => "unpaired",
            State::Error => "error",
        }
    }
}

/// How things are, for the panel.
pub struct Now {
    pub state: State,
    pub message: String,
    pub on: Option<bool>, // whether the lamp is lit, None until it is known
    switched: Option<Instant>,
    looked: Option<Instant>,
    pub lamp: String,
    pub output: String,
    pub quiet: bool,
    pub frame: Vec<[u8; 3]>,
    pub meter: [f64; BANDS],
    pub bpm: f64,
    pub effect: &'static str,
}

impl Now {
    fn rest(&mut self) {
        self.quiet = true;
        self.frame = vec![[0; 3]];
        (self.meter, self.bpm, self.effect) = ([0.0; BANDS], 0.0, "");
    }

    fn note(&mut self, on: bool) {
        (self.on, self.switched) = (Some(on), Some(Instant::now()));
    }

    /// Believes what the lamp said, unless it was switched just before: some firmware is slow to notice.
    fn seen(&mut self, on: Option<bool>, began: Instant, switched: Option<Instant>) {
        let settled = switched.is_none_or(|at| began.saturating_duration_since(at) > Duration::from_secs(2));
        if let Some(on) = on
            && self.on != Some(on)
            && switched == self.switched
            && settled
        {
            self.note(on);
        }
    }
}

/// The sound and what is known about it.
struct Ears {
    recorder: Recorder,
    analyser: Analyser,
}

/// One time the show runs, shared with the thread that watches the lamp.
#[derive(Default)]
struct Turn {
    done: Flag,
    taken_over: AtomicBool,
}

/// A frame that waits until the sound has reached the headphones.
struct Later {
    at: Instant,
    frame: Vec<[u8; 3]>,
    meter: [f64; BANDS],
    bpm: f64,
    effect: &'static str,
}

pub struct Show {
    pub files: Files,
    fps: f64,
    leds: Option<usize>,
    settings: Mutex<Arc<Settings>>,
    pub now: Mutex<Now>,
    pub song: Mutex<Song>,
    job: Mutex<Option<JoinHandle<()>>>,
    stopping: Flag,
    testing: Mutex<Option<Instant>>,
    pub frames: AtomicU64,
    pub beats: AtomicU64,
}

impl Show {
    pub fn new(files: Files, settings: Settings, fps: f64, leds: Option<usize>) -> Arc<Show> {
        let mut now = Now {
            state: State::Stopped,
            message: String::new(),
            on: None,
            switched: None,
            looked: None,
            lamp: String::new(),
            output: String::new(),
            quiet: true,
            frame: vec![],
            meter: [0.0; BANDS],
            bpm: 0.0,
            effect: "",
        };
        now.rest();
        let show = Arc::new(Show {
            files,
            fps,
            leds,
            settings: Mutex::new(Arc::new(settings)),
            now: Mutex::new(now),
            song: Mutex::default(),
            job: Mutex::new(None),
            stopping: Flag::default(),
            testing: Mutex::new(None),
            frames: AtomicU64::new(0),
            beats: AtomicU64::new(0),
        });
        let playing = show.clone();
        thread::spawn(move || crate::song::follow(&playing.song, || playing.settings().page == Page::Sound));
        show
    }

    pub fn settings(&self) -> Arc<Settings> {
        lock(&self.settings).clone()
    }

    /// Changes the lights at once and remembers it.
    pub fn change(&self, changes: &Json) -> std::io::Result<()> {
        let mut current = lock(&self.settings);
        let mut next = Settings::clone(&current);
        next.merge(changes);
        *current = Arc::new(next);
        self.files.write(Files::SETTINGS, &current.json())
    }

    pub fn state(&self) -> State {
        lock(&self.now).state
    }

    pub fn start(self: &Arc<Self>) {
        if self.state() == State::Off {
            lock(&self.now).note(true);
        } else {
            self.launch(State::Starting, |show| show.play());
        }
    }

    /// Switches the lamp itself on or off. A running show waits while it is off and then goes on.
    pub fn power(self: &Arc<Self>, on: bool) {
        if matches!(self.state(), State::Running | State::Off) {
            lock(&self.now).note(on);
        } else {
            self.launch(State::Switching, move |show| show.switch(on));
        }
    }

    pub fn pair(self: &Arc<Self>) {
        self.launch(State::Pairing, |show| show.find_and_pair());
    }

    pub fn stop(&self) {
        let job = lock(&self.job);
        self.stopping.set(true);
        let end = Instant::now() + Duration::from_secs(10);
        while job.as_ref().is_some_and(|j| !j.is_finished()) && Instant::now() < end {
            thread::sleep(Duration::from_millis(5));
        }
    }

    /// Flashes white on every kick. The panel repeats this while its test is open, so it can't get stuck.
    pub fn test_delay(&self, on: bool) {
        *lock(&self.testing) = on.then(|| Instant::now() + Duration::from_secs(3));
    }

    /// Notices the button on the lamp's cable while nothing plays. An open page keeps calling this.
    pub fn glance(self: &Arc<Self>) {
        let mut now = lock(&self.now);
        let due = now.looked.is_none_or(|at| at.elapsed() > Duration::from_secs(3));
        if matches!(now.state, State::Stopped | State::Error) && due {
            now.looked = Some(Instant::now());
            let show = self.clone();
            thread::spawn(move || {
                let config = show.files.read(Files::LAMP);
                let (began, switched) = (Instant::now(), lock(&show.now).switched);
                if let Some((ip, token)) = lamp::paired(&config)
                    && let Ok(on) = Lamp::new(ip, token).and_then(|lamp| lamp.is_on())
                {
                    let mut now = lock(&show.now);
                    if matches!(now.state, State::Stopped | State::Error) {
                        now.seen(on, began, switched);
                    }
                }
            });
        }
    }

    fn launch(self: &Arc<Self>, state: State, work: impl FnOnce(&Show) -> Answer<()> + Send + 'static) {
        let mut job = lock(&self.job);
        if job.as_ref().is_some_and(|j| !j.is_finished()) {
            return;
        }
        self.stopping.set(false);
        self.tell(state, "");
        let show = self.clone();
        *job = thread::Builder::new()
            .name("show".into())
            .spawn(move || {
                let result = catch_unwind(AssertUnwindSafe(|| work(&show)));
                let result = result.unwrap_or_else(|_| Err(Trouble::Network("the program made a mistake".into())));
                let mut now = lock(&show.now);
                match result {
                    Ok(()) if now.state == State::Unpaired => (),
                    Ok(()) => now.state = State::Stopped,
                    Err(Trouble::Refused(401 | 403)) => {
                        (now.state, now.message) = (State::Unpaired, "The lamp no longer accepts this PC, so pair it again.".into());
                    }
                    Err(Trouble::Fixable(text)) => (now.state, now.message) = (State::Error, text),
                    Err(other) => (now.state, now.message) = (State::Error, format!("Something went wrong: {other}.")),
                }
                now.rest();
            })
            .ok();
    }

    fn tell(&self, state: State, message: &str) {
        let mut now = lock(&self.now);
        (now.state, now.message) = (state, message.into());
    }

    fn save(&self, config: &Json) -> Answer<()> {
        let problem = |_| Trouble::Fixable(format!("Couldn't save {}. Check that the program's folder can be written to.", Files::LAMP));
        self.files.write(Files::LAMP, config).map_err(problem)
    }

    fn find_and_pair(&self) -> Answer<()> {
        let addresses = lamp::on_this_network();
        if addresses.is_empty() {
            self.tell(State::Unpaired, "No Nanoleaf light answered. Check that it's on and uses the same Wi-Fi as this PC.");
            return Ok(());
        }
        match lamp::pair(&addresses, Duration::from_secs(120), || self.stopping.is_up()) {
            Some(config) => {
                self.save(&config)?;
                self.tell(State::Starting, "");
                self.play()
            }
            None if self.stopping.is_up() => {
                self.tell(State::Unpaired, "");
                Ok(())
            }
            None => {
                self.tell(State::Unpaired, "The lamp never opened its pairing window. Try again and tap Connect to API.");
                Ok(())
            }
        }
    }

    /// Notices when the Nanoleaf app or another program takes the lamp over, or someone switches it on or off.
    fn watch(&self, lamp: &Lamp, turn: &Turn) {
        loop {
            let off = lock(&self.now).on == Some(false);
            if turn.done.wait(Duration::from_secs(if off { 1 } else { 3 })) {
                return;
            }
            let (began, switched) = (Instant::now(), lock(&self.now).switched);
            let (Ok(scene), Ok(on)) = (lamp.scene(), lamp.is_on()) else { continue };
            if turn.done.is_up() {
                return;
            }
            let mut now = lock(&self.now);
            if scene.is_empty() || scene.starts_with('*') {
                now.seen(on, began, switched);
                continue;
            }
            turn.taken_over.store(true, Ordering::Relaxed);
            now.message = format!("The lamp was switched to {scene}. Press Start to take it back.");
            now.note(true);
            drop(now);
            self.stopping.set(true);
            return;
        }
    }

    /// The lamp, what it says about itself, and the file to reach it. None if it isn't paired.
    fn connect(&self) -> Answer<Option<(Lamp, Json, Json)>> {
        let mut config = self.files.read(Files::LAMP);
        let Some(saved) = lamp::paired(&config) else {
            self.tell(State::Unpaired, "");
            return Ok(None);
        };
        let (lamp, info) = lamp::connect(saved)?;
        if lamp.ip != saved.0 {
            config.set("ip", lamp.ip.as_str());
            self.save(&config)?;
        }
        Ok(Some((lamp, info, config)))
    }

    /// The lamp's own scene, and whether it is still under live control, so that the scene is the saved one.
    ///
    /// That happens after a crash, or if the lamp was off when the show ended.
    fn own_scene(lamp: &Lamp, config: &Json) -> Answer<(String, bool)> {
        let scene = lamp.scene()?;
        let live = scene.starts_with('*') || scene.is_empty() && config.get("live") == Some(&Json::Bool(true));
        Ok((if live { lamp::scene_name(config.get("scene")) } else { scene }, live))
    }

    fn remember(&self, config: &mut Json, scene: &str, live: bool) -> Answer<()> {
        config.set("scene", scene);
        config.set("live", live);
        self.save(config)
    }

    fn give_back(&self, lamp: &Lamp, config: &mut Json, scene: &str, leds: usize) -> Answer<()> {
        if scene.is_empty() {
            lamp.send(&vec![WARM_WHITE; leds]);
        } else {
            lamp.show_scene(scene)?;
        }
        self.remember(config, scene, false)
    }

    fn count(&self, lamp: &Lamp) -> Answer<usize> {
        self.leds.map_or_else(|| lamp.led_count(), Ok)
    }

    /// Switches the lamp while no show is running.
    fn switch(&self, on: bool) -> Answer<()> {
        let Some((lamp, _, mut config)) = self.connect()? else { return Ok(()) };
        lamp.power(on)?;
        lock(&self.now).note(on);
        if on {
            let (scene, live) = Show::own_scene(&lamp, &config)?;
            if live {
                // nothing sends it light, so it would stay dark
                self.give_back(&lamp, &mut config, &scene, self.count(&lamp)?)?;
            }
        }
        Ok(())
    }

    fn play(&self) -> Answer<()> {
        let Some((lamp, info, mut config)) = self.connect()? else { return Ok(()) };
        let (scene, _) = Show::own_scene(&lamp, &config)?;
        let leds = self.count(&lamp)?;
        lock(&self.now).lamp = info.get("name").and_then(Json::text).unwrap_or("Lamp").into();
        let mut ears = if self.settings().page == Page::Sound { Some(self.listen()?) } else { None };
        self.remember(&mut config, &scene, true)?;

        let (turn, mut live) = (Turn::default(), false);
        let lit = thread::scope(|scope| {
            let result = catch_unwind(AssertUnwindSafe(|| {
                let mut dark = lock(&self.now).on == Some(false) || lamp.is_on()? == Some(false);
                while !self.stopping.is_up() {
                    {
                        let mut now = lock(&self.now);
                        now.note(true);
                        now.frame = vec![[0; 3]; leds];
                    }
                    lamp.take_control()?;
                    if dark {
                        lamp.power(true)?;
                    }
                    lock(&self.now).state = State::Running;
                    if !live {
                        live = true;
                        scope.spawn(|| self.watch(&lamp, &turn));
                    }
                    self.perform(Stage::new(leds, None), &lamp, &mut ears)?;
                    if lock(&self.now).on == Some(false) {
                        lamp.power(false)?;
                        self.stop_listening(&mut ears);
                        let mut now = lock(&self.now);
                        now.rest();
                        (now.state, dark) = (State::Off, true);
                        drop(now);
                        while lock(&self.now).on == Some(false) && !self.stopping.wait(Duration::from_millis(50)) {}
                    }
                }
                Ok(())
            }));
            turn.done.set(true); // or the thread that watches never ends
            result
        });
        self.stop_listening(&mut ears);
        let after = if live && turn.taken_over.load(Ordering::Relaxed) {
            self.remember(&mut config, &scene, false)
        } else if live && lock(&self.now).on != Some(false) {
            self.give_back(&lamp, &mut config, &scene, leds) // a lamp that someone switched off stays off
        } else {
            Ok(())
        };
        lit.unwrap_or_else(|_| Err(Trouble::Network("the program made a mistake".into()))).and(after)
    }

    fn listen(&self) -> Answer<Ears> {
        let none = || Trouble::Fixable("Windows has no sound output right now. Connect headphones or speakers.".into());
        let recorder = Recorder::open().ok_or_else(none)?;
        lock(&self.now).output = recorder.name.clone();
        Ok(Ears { analyser: Analyser::new(recorder.rate), recorder })
    }

    fn stop_listening(&self, ears: &mut Option<Ears>) {
        *ears = None;
        let mut now = lock(&self.now);
        now.output.clear();
        (now.quiet, now.meter, now.bpm) = (true, [0.0; BANDS], 0.0);
    }

    /// Draws and sends until the show is stopped or the lamp is switched off.
    fn perform(&self, mut stage: Stage, lamp: &Lamp, ears: &mut Option<Ears>) -> Answer<()> {
        let mut waiting: VecDeque<Later> = VecDeque::new();
        let begin = Instant::now();
        let (mut last, mut next, mut reopened) = (begin, begin, begin);
        self.frames.store(0, Ordering::Relaxed);
        while !self.stopping.is_up() && lock(&self.now).on != Some(false) {
            next += Duration::from_secs_f64(1.0 / self.fps);
            thread::sleep(next.saturating_duration_since(Instant::now()));
            let now = Instant::now();
            if now.duration_since(next) > Duration::from_millis(250) {
                next = now; // don't try to catch up after a hiccup
            }
            let dt = now.duration_since(last).as_secs_f64();
            last = now;
            self.frames.fetch_add(1, Ordering::Relaxed);

            let settings = self.settings();
            if settings.page == Page::Effects {
                // these run by themselves, so nothing listens
                if ears.is_some() {
                    self.stop_listening(ears);
                    waiting.clear();
                }
                let frame = stage.draw(&SILENCE, dt, &settings.effects, None, 0.0, settings.sound.flip);
                lamp.send(&frame);
                let mut now = lock(&self.now);
                (now.frame, now.effect) = (frame, stage.key());
                continue;
            }
            if ears.is_none() {
                *ears = Some(self.listen()?);
                stage.kicks = 0;
            }
            let Some(Ears { recorder, analyser }) = ears else { continue };

            // Silence can mean the output changed, for example headphones to speakers.
            let quiet = recorder.quiet_for();
            if quiet > 3.0 && now.duration_since(reopened) > Duration::from_secs(5) {
                reopened = now;
                match recorder.again() {
                    Some(changed) => {
                        lock(&self.now).output = recorder.name.clone();
                        if changed {
                            (*analyser, stage.kicks) = (Analyser::new(recorder.rate), 0);
                        }
                    }
                    None => lock(&self.now).output = "nothing, Windows has no sound output".into(),
                }
            }

            let testing = lock(&self.testing).is_some_and(|end| now < end);
            let test = testing.then(|| delay_test(&settings.sound));
            let look = test.as_ref().unwrap_or(&settings.sound);
            analyser.sensitivity = look.sensitivity;
            recorder.windows(now, |window| analyser.step(window));
            let cover = lock(&self.song).colours.clone();
            let heard = &analyser.heard;
            waiting.push_back(Later {
                at: now,
                frame: stage.draw(heard, dt, look, cover.as_deref(), quiet, look.flip),
                meter: heard.spectrum,
                bpm: heard.bpm,
                effect: stage.key(),
            });
            self.beats.store(heard.kick.count, Ordering::Relaxed);
            let mut due = None;
            while waiting.front().is_some_and(|f| now.duration_since(f.at).as_secs_f64() >= look.delay / 1000.0 - 0.004) {
                due = waiting.pop_front();
            }
            if let Some(later) = &due {
                lamp.send(&later.frame);
            }
            let mut now = lock(&self.now);
            now.quiet = quiet > 1.0;
            if let Some(later) = due {
                (now.frame, now.meter, now.bpm, now.effect) = (later.frame, later.meter, later.bpm, later.effect);
            }
        }
        Ok(())
    }
}
