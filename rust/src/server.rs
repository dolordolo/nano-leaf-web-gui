//! The control panel: a small web server that only this PC can reach.
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use crate::colour::{Colour, from_picture, swatch};
use crate::demo;
use crate::effects::SOUND;
use crate::json::Json;
use crate::palettes::PALETTES;
use crate::presets::{self, Preset, Presets};
use crate::scenes::SCENES;
use crate::settings::{LIMITS, Look, MAX_CUSTOM, NAME_LENGTH, Page};
use crate::show::{Files, Flag, Show, State};
use crate::text::{base64, from_base64};
use crate::{lock, object};

pub const PORT: u16 = 47824;
const PAGE: &str = include_str!("../../web/index.html");
const LARGEST_HEAD: usize = 16384;
const LARGEST_BODY: usize = 32768;
const MOST_CONNECTIONS: usize = 100;

pub struct Panel {
    show: Arc<Show>,
    port: u16,
    presets: Mutex<(Presets, usize)>, // and how often they were changed
    pages: AtomicUsize,               // how many are open now
    connections: AtomicUsize,
    used: Mutex<Instant>,
    quit: Flag,
}

struct Request {
    method: String,
    path: String,
    fields: Vec<(String, String)>,
    body: Vec<u8>,
}

impl Request {
    fn field(&self, name: &str) -> Option<&str> {
        self.fields.iter().find(|(key, _)| key.eq_ignore_ascii_case(name)).map(|(_, value)| value.as_str())
    }
}

struct Reply {
    status: u16,
    kind: &'static str,
    body: Vec<u8>,
}

impl Reply {
    fn status(status: u16) -> Reply {
        Reply { status, kind: "application/json", body: vec![] }
    }

    fn json(value: &Json) -> Reply {
        Reply { body: value.to_string().into_bytes(), ..Reply::status(200) }
    }

    fn send(&self, to: &mut TcpStream) -> io::Result<()> {
        let reason = match self.status {
            200 => "OK",
            400 => "Bad Request",
            403 => "Forbidden",
            404 => "Not Found",
            409 => "Conflict",
            _ => "Internal Server Error",
        };
        let mut all = format!(
            "HTTP/1.1 {} {reason}\r\nContent-Type: {}\r\nContent-Length: {}\r\nCache-Control: no-store\r\n\r\n",
            self.status,
            self.kind,
            self.body.len()
        )
        .into_bytes();
        all.extend(&self.body);
        to.write_all(&all)
    }
}

/// Counts something for as long as it lives.
struct Counted<'a>(&'a AtomicUsize);

impl<'a> Counted<'a> {
    fn new(counter: &'a AtomicUsize) -> Counted<'a> {
        counter.fetch_add(1, Ordering::Relaxed);
        Counted(counter)
    }
}

impl Drop for Counted<'_> {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::Relaxed);
    }
}

impl Panel {
    /// Fails if the panel is already running.
    pub fn open(show: Arc<Show>, port: u16) -> io::Result<Arc<Panel>> {
        let listener = TcpListener::bind(("127.0.0.1", port))?;
        let presets = Presets::read(&show.files.read(Files::PRESETS));
        let panel = Arc::new(Panel {
            show,
            port: listener.local_addr()?.port(),
            presets: Mutex::new((presets, 1)),
            pages: AtomicUsize::new(0),
            connections: AtomicUsize::new(0),
            used: Mutex::new(Instant::now()),
            quit: Flag::default(),
        });
        let door = panel.clone();
        std::thread::spawn(move || {
            for client in listener.incoming() {
                let (Ok(client), true) = (client, door.connections.load(Ordering::Relaxed) < MOST_CONNECTIONS) else { continue };
                let panel = door.clone();
                let _ = std::thread::Builder::new().spawn(move || {
                    let _counted = Counted::new(&panel.connections);
                    let _ = panel.talk(client); // it ends with an error when the tab is closed, which is fine
                });
            }
        });
        Ok(panel)
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    /// Returns when someone presses Quit, or when the show is stopped and no page was open for this long.
    pub fn wait(&self, patience: Duration) {
        while !self.quit.wait(Duration::from_millis(200)) {
            let idle = self.pages.load(Ordering::Relaxed) == 0 && matches!(self.show.state(), State::Stopped | State::Error);
            if !idle {
                *lock(&self.used) = Instant::now();
            } else if lock(&self.used).elapsed() > patience {
                return;
            }
        }
    }

    fn talk(&self, mut client: TcpStream) -> io::Result<()> {
        client.set_nodelay(true)?;
        client.set_read_timeout(Some(Duration::from_secs(60)))?;
        client.set_write_timeout(Some(Duration::from_secs(20)))?;
        let mut data = vec![];
        loop {
            let Some(size) = head(&mut client, &mut data)? else { return Ok(()) };
            let Some(mut request) = parse(&data[..size]) else {
                return refuse(client, 400);
            };
            data.drain(..size);
            *lock(&self.used) = Instant::now();
            if request.method == "POST" {
                let size = request.field("Content-Length").and_then(digits).filter(|s| *s <= LARGEST_BODY);
                let fine = request.field("Content-Type") == Some("application/json") && request.field("Transfer-Encoding").is_none();
                let (Some(size), true, true) = (size, fine, self.allowed(&request)) else {
                    return refuse(client, 403);
                };
                while data.len() < size {
                    let mut part = [0; 4096];
                    let count = client.read(&mut part)?;
                    if count == 0 {
                        return Ok(());
                    }
                    data.extend_from_slice(&part[..count]);
                }
                request.body = data.drain(..size).collect();
                let quit = request.path == "/quit";
                self.post(&request).send(&mut client)?;
                if quit {
                    self.quit.set(true);
                }
            } else if request.method != "GET" {
                return refuse(client, 404);
            } else if !self.allowed(&request) {
                Reply::status(403).send(&mut client)?;
            } else if request.path == "/events" {
                return self.events(client);
            } else {
                self.get(&request.path).send(&mut client)?;
            }
            if request.field("Connection").is_some_and(|v| v.eq_ignore_ascii_case("close")) {
                return Ok(());
            }
        }
    }

    /// Refuses other websites that try to reach the panel through the browser.
    fn allowed(&self, request: &Request) -> bool {
        let hosts = [format!("127.0.0.1:{}", self.port), format!("localhost:{}", self.port)];
        let ours = |host: &str| hosts.iter().any(|h| h == host);
        let origin = request.field("Origin").is_none_or(|o| o.strip_prefix("http://").is_some_and(ours));
        origin && request.field("Host").is_some_and(ours)
    }

    fn snapshot(&self) -> Json {
        let (settings, song) = (self.show.settings().json(), lock(&self.show.song).clone());
        let list = |colours: &Vec<Colour>| Json::List(colours.iter().map(|c| c.to_string().into()).collect());
        let song = object! {
            "title" => song.title, "artist" => song.artist, "version" => song.version, "cover" => song.cover.is_some(),
            "colours" => song.colours.as_ref().map(list),
        };
        let presets = lock(&self.presets).1;
        let now = lock(&self.show.now);
        object! {
            "page" => version(), "presets" => presets, "state" => now.state.name(), "message" => now.message.as_str(),
            "on" => now.on, "lamp" => now.lamp.as_str(), "output" => now.output.as_str(), "quiet" => now.quiet,
            "settings" => settings, "effect" => now.effect, "bpm" => now.bpm.round_ties_even(),
            "meter" => now.meter.iter().map(|v| (v * 100.0).round_ties_even().into()).collect::<Vec<Json>>(),
            "leds" => now.frame.iter().map(|led| Colour(*led).to_string().into()).collect::<Vec<Json>>(),
            "song" => song,
        }
    }

    /// A short summary for scripts, such as an assistant that installs this for someone.
    fn status(&self) -> Json {
        let (settings, now) = (self.show.settings(), lock(&self.show.now));
        object! {
            "state" => now.state.name(), "message" => now.message.as_str(), "page" => settings.page.name(),
            "light" => now.lamp.as_str(), "light_is_on" => now.on,
            "leds" => if now.state == State::Running { now.frame.len() } else { 0 },
            "listening_to" => now.output.as_str(), "music_playing" => !now.quiet,
        }
    }

    fn events(&self, mut client: TcpStream) -> io::Result<()> {
        let _counted = Counted::new(&self.pages);
        client.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n")?;
        loop {
            self.show.glance();
            client.write_all(format!("data: {}\n\n", self.snapshot()).as_bytes())?;
            std::thread::sleep(Duration::from_millis(40));
        }
    }

    fn get(&self, path: &str) -> Reply {
        let settings = self.show.settings();
        let cover = || lock(&self.show.song).colours.clone();
        match path.split('?').next().unwrap_or("") {
            "/" => page(settings.page), // without a name, the page that drives the lamp now
            "/sound" => page(Page::Sound),
            "/effects" => page(Page::Effects),
            "/status" => Reply { body: self.status().pretty().into_bytes(), ..Reply::status(200) },
            "/previews" => previews(&settings.sound, SOUND.iter().map(|e| e.key), cover().as_deref()),
            "/previews/effects" => previews(&settings.effects, SCENES.iter().map(|e| e.key), None),
            "/presets" => Reply::json(&self.presets(Page::Sound)),
            "/presets/effects" => Reply::json(&self.presets(Page::Effects)),
            "/cover" => match &lock(&self.show.song).cover {
                Some(cover) => Reply { kind: "image/jpeg", body: cover.to_vec(), ..Reply::status(200) },
                None => Reply::status(404),
            },
            #[cfg(feature = "testing")]
            "/testing" => {
                use crate::audio::source::{OPEN, OPENED};
                Reply::json(&object! {
                    "opened" => OPENED.load(Ordering::Relaxed), "open" => OPEN.load(Ordering::Relaxed), "pages" => self.pages.load(Ordering::Relaxed),
                })
            }
            _ => Reply::status(404),
        }
    }

    /// The presets of one page, each with a picture of what it does.
    fn presets(&self, page: Page) -> Json {
        let (settings, cover) = (self.show.settings(), lock(&self.show.song).colours.clone());
        let mut presets = lock(&self.presets);
        let picture = |preset: &Preset| {
            let now = if page == Page::Sound { &settings.sound } else { &settings.effects };
            let look = Look { delay: now.delay, flip: now.flip, glow: now.glow, ..preset.look.clone() };
            let mut json = preset.json();
            json.set("preview", base64(&demo::preview(&look, cover.as_deref())));
            json
        };
        let version = presets.1;
        object! { "version" => version, "presets" => presets.0.of(page).iter().map(picture).collect::<Vec<Json>>() }
    }

    fn save_presets(&self, page: Page, body: &Json) -> Reply {
        if body.get("presets").and_then(Json::list).is_none() {
            return Reply::status(404);
        }
        {
            let mut presets = lock(&self.presets);
            if body.get("version").and_then(Json::number) != Some(presets.1 as f64) {
                return Reply::status(409); // another tab changed them first
            }
            *presets.0.of(page) = presets::cleaned(body.get("presets"), page);
            presets.1 += 1;
            if self.show.files.write(Files::PRESETS, &presets.0.json()).is_err() {
                return Reply::status(500);
            }
        }
        Reply::json(&self.presets(page))
    }

    fn post(&self, request: &Request) -> Reply {
        let Some(body) = Json::parse(&request.body) else { return Reply::status(400) };
        let show = &self.show;
        match (request.path.as_str(), &body) {
            ("/settings", Json::Object(_)) => {
                if show.change(&body).is_err() {
                    return Reply::status(500);
                }
            }
            ("/presets", _) => return self.save_presets(Page::Sound, &body),
            ("/presets/effects", _) => return self.save_presets(Page::Effects, &body),
            ("/picture", Json::Object(_)) => {
                // a small copy of a picture, only to read its colours
                let pixels = body.get("pixels").and_then(Json::text).and_then(from_base64).unwrap_or_default();
                let (pixels, rest) = pixels.as_chunks::<3>();
                if pixels.is_empty() || !rest.is_empty() {
                    return Reply::status(400);
                }
                let colours = from_picture(&pixels.iter().map(|p| Colour(*p)).collect::<Vec<_>>());
                let colours: Vec<Json> = colours.iter().take(MAX_CUSTOM).map(|c| c.to_string().into()).collect();
                return Reply::json(&object! { "colours" => colours });
            }
            ("/start", _) => show.start(),
            ("/stop" | "/quit", _) => show.stop(),
            ("/power", _) => match body.get("on") {
                Some(Json::Bool(on)) => show.power(*on),
                _ => return Reply::status(404),
            },
            ("/test", Json::Object(_)) => show.test_delay(body.get("on") == Some(&Json::Bool(true))),
            ("/pair", _) => show.pair(),
            #[cfg(feature = "testing")]
            ("/testing", _) => {
                let sound = body.get("sound").and_then(Json::number).unwrap_or(0.0);
                crate::audio::source::PLAYS.store(sound as usize, Ordering::Relaxed);
            }
            _ => return Reply::status(404),
        }
        Reply::json(&self.snapshot())
    }
}

/// Answers and hangs up. What is still on its way is read first, or the other side would only see a broken connection.
fn refuse(mut client: TcpStream, status: u16) -> io::Result<()> {
    Reply::status(status).send(&mut client)?;
    client.shutdown(Shutdown::Write)?;
    client.set_read_timeout(Some(Duration::from_millis(500)))?;
    let (end, mut part) = (Instant::now() + Duration::from_secs(2), [0; 4096]);
    while client.read(&mut part)? > 0 && Instant::now() < end {}
    Ok(())
}

/// Reads up to the empty line after the fields and returns where the body begins. None if the other side is done.
fn head(client: &mut TcpStream, data: &mut Vec<u8>) -> io::Result<Option<usize>> {
    loop {
        if let Some(at) = data.windows(4).position(|w| w == b"\r\n\r\n") {
            return Ok(Some(at + 4));
        }
        if data.len() > LARGEST_HEAD {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let mut part = [0; 4096];
        match client.read(&mut part)? {
            0 => return Ok(None),
            count => data.extend_from_slice(&part[..count]),
        }
    }
}

fn parse(head: &[u8]) -> Option<Request> {
    let mut lines = std::str::from_utf8(head).ok()?.split("\r\n");
    let mut first = lines.next()?.split(' ');
    let (method, path, version) = (first.next()?.into(), first.next()?.into(), first.next()?);
    if !version.starts_with("HTTP/1.") || first.next().is_some() {
        return None;
    }
    let mut fields = vec![];
    for line in lines.take_while(|line| !line.is_empty()) {
        let (key, value) = line.split_once(':')?;
        fields.push((key.to_string(), value.trim().to_string()));
    }
    Some(Request { method, path, fields, body: vec![] })
}

fn digits(text: &str) -> Option<usize> {
    text.bytes().all(|b| b.is_ascii_digit()).then(|| text.parse().ok())?
}

/// Changes when the page does, so an open tab loads the new one.
fn version() -> u64 {
    PAGE.bytes().fold(0xcbf29ce484222325, |hash: u64, b| (hash ^ b as u64).wrapping_mul(0x100000001b3)) >> 20
}

/// Both pages are the same file. They get their own effects, settings and presets.
fn page(page: Page) -> Reply {
    let extra = if page == Page::Sound { None } else { Some(&SCENES[..]) };
    let effects = extra.unwrap_or(&SOUND[..]).iter().map(|e| {
        (e.key.to_string(), object! { "name" => e.name, "hint" => e.hint, "still" => e.still, "own" => e.own_colours })
    });
    let list = |colours: &[Colour]| Json::List(colours.iter().map(|c| c.to_string().into()).collect());
    let palettes = PALETTES.iter().map(|p| {
        let swatch = list(&swatch(p.colours, 24));
        (p.key.to_string(), object! { "group" => p.group, "name" => p.name, "colours" => list(p.colours), "swatch" => swatch })
    });
    let limits = LIMITS.iter().map(|(key, low, high)| (key.to_string(), vec![Json::from(*low), Json::from(*high)].into()));
    let keys: Vec<Json> = page.preset_keys().iter().map(|k| (*k).into()).collect();
    let options = object! {
        "page" => page.name(), "effects" => Json::Object(effects.collect()), "palettes" => Json::Object(palettes.collect()),
        "defaults" => Look::new(page).json(), "limits" => Json::Object(limits.collect()), "maxCustom" => MAX_CUSTOM,
        "presets" => object! { "keys" => keys, "most" => presets::MOST, "nameLength" => NAME_LENGTH },
        "preview" => object! { "width" => demo::WIDTH, "height" => demo::HEIGHT },
    };
    let text = PAGE.replace("<body>", &format!("<body class=\"page-{}\">", page.name())).replace("/*OPTIONS*/null", &options.to_string());
    Reply { kind: "text/html; charset=utf-8", body: text.into_bytes(), ..Reply::status(200) }
}

fn previews(look: &Look, effects: impl Iterator<Item = &'static str>, cover: Option<&[Colour]>) -> Reply {
    let picture = |mode| (mode, demo::preview(&Look { mode, ..look.clone() }, cover));
    Reply::json(&Json::Object(effects.map(picture).map(|(mode, p)| (mode.to_string(), base64(&p).into())).collect()))
}
