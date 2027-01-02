//! The effects that follow sound. Each one turns the analysed sound into a colour for every LED.
//!
//! x runs from 0 at the bottom of the lamp to 1 at the top. draw() fills in a colour for each LED, 0 to 1.
//! To add an effect, write a type that implements Effect and list it in SOUND.
use crate::analysis::{BANDS, Heard};
use crate::colour::{Ink, Rgb, map2};
use crate::rng::Rng;

pub trait Effect: Send {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]);
}

pub struct About {
    pub key: &'static str,
    pub name: &'static str,
    pub hint: &'static str,
    pub jump: f64,         // how far a kick moves the palette along
    pub still: bool,       // nothing in it moves, so speed makes no difference
    pub own_colours: bool, // it doesn't use the palette
    pub make: fn(usize, Option<u64>) -> Box<dyn Effect>,
}

pub const fn about(key: &'static str, name: &'static str, hint: &'static str, make: fn(usize, Option<u64>) -> Box<dyn Effect>) -> About {
    About { key, name, hint, jump: 1.0, still: false, own_colours: false, make }
}

pub static SOUND: [About; 11] = [
    about("pulse", "Pulse", "The whole lamp hits with the beat", |n, _| Box::new(Pulse(heights(n)))),
    about("fusion", "Fusion", "Spectrum and Pulse in one", |n, seed| Box::new(Fusion::new(n, seed))),
    about("spectrum", "Spectrum", "Bass at the bottom, treble at the top", |n, _| Box::new(Spectrum { x: heights(n), trail: vec![0.0; n] })),
    about("level", "Level", "Fills up with loudness", |n, _| Box::new(Level { x: heights(n), cap: 0.0, fall: 0.0 })),
    about("burst", "Burst", "Bursts out from the middle", |n, _| Box::new(Burst { x: heights(n), size: 0.0 })),
    about("ripple", "Ripple", "Kicks shoot up, snares fall down", |n, seed| Box::new(Ripple::new(n, seed))),
    about("flow", "Flow", "Sound rises up the lamp like smoke", |n, _| Box::new(Flow { smoke: vec![[0.0; 3]; n * Flow::DETAIL], owed: 0.0 })),
    About { jump: 0.0, ..about("fire", "Fire", "Flames that the bass feeds", |n, seed| Box::new(Fire::new(n, Rng::new(seed)))) },
    about("sparks", "Sparks", "Hi-hats glitter over a bass glow", |n, seed| Box::new(Sparks::new(n, seed))),
    about("bounce", "Bounce", "A ball that lands on every beat", |n, _| Box::new(Bounce::new(n))),
    About { jump: 0.0, ..about("aurora", "Aurora", "Slow curtains of color for calm music", |n, seed| Box::new(Aurora::new(n, seed))) },
];

/// For the delay test: a short, hard flash on every kick and nothing else.
pub static FLASH: About = About { jump: 0.0, ..about("flash", "Flash", "", |_, _| Box::new(Flash { hits: Hits::default(), since: 1.0 })) };

/// Where every LED is.
pub fn heights(leds: usize) -> Vec<f64> {
    (0..leds).map(|i| if leds > 1 { i as f64 / (leds - 1) as f64 } else { 0.0 }).collect()
}

pub fn bump(x: f64, centre: f64, width: f64) -> f64 {
    (-((x - centre) / width).powi(2)).exp()
}

pub fn fade(dt: f64, seconds: f64) -> f64 {
    (-dt / seconds).exp()
}

/// Mixes white into a colour.
pub fn whiten(rgb: Rgb, white: f64) -> Rgb {
    rgb.map(|v| v * (1.0 - white) + white)
}

pub fn dim(rgb: Rgb, light: f64) -> Rgb {
    rgb.map(|v| v * light)
}

pub fn brighter(a: Rgb, b: Rgb) -> Rgb {
    map2(a, b, f64::max)
}

fn on(yes: bool) -> f64 {
    if yes { 1.0 } else { 0.0 }
}

/// Keeps the newest ones.
fn last<T>(items: &mut Vec<T>, count: usize) {
    items.drain(..items.len().saturating_sub(count));
}

/// The spectrum spread out over the lamp.
fn spectrum(a: &Heard, x: f64) -> f64 {
    let at = x * (BANDS - 1) as f64;
    let (from, part) = (at as usize, at % 1.0);
    let next = a.spectrum[(from + 1).min(BANDS - 1)];
    a.spectrum[from] + (next - a.spectrum[from]) * part
}

/// Which of kick, snare and hi-hat were struck since the last frame.
#[derive(Default)]
struct Hits(Option<[u64; 3]>);

impl Hits {
    fn struck(&mut self, a: &Heard) -> [bool; 3] {
        let now = [a.kick.count, a.snare.count, a.hat.count];
        let before = self.0.replace(now).unwrap_or(now);
        [0, 1, 2].map(|i| now[i] != before[i])
    }
}

struct Pulse(Vec<f64>);

impl Effect for Pulse {
    fn draw(&mut self, a: &Heard, _: f64, ink: &Ink, out: &mut [Rgb]) {
        let [bass, mid, high] = a.levels;
        let light = 0.05 * on(bass + mid > 0.02) + 0.45 * bass + 0.15 * mid + 0.45 * a.kick.level;
        for (led, x) in out.iter_mut().zip(&self.0) {
            *led = dim(whiten(ink.paint(ink.spread * x), 0.35 * high), light.min(1.0).powf(1.3));
        }
    }
}

struct Fusion {
    x: Vec<f64>,
    rng: Rng,
    hits: Hits,
    waves: Vec<(f64, f64)>, // position and strength
    glint: Vec<f64>,
}

impl Fusion {
    fn new(n: usize, seed: Option<u64>) -> Fusion {
        Fusion { x: heights(n), rng: Rng::new(seed), hits: Hits::default(), waves: vec![], glint: vec![0.0; n] }
    }
}

impl Effect for Fusion {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let [kick, _, hat] = self.hits.struck(a);
        if kick {
            self.waves.push((0.0, a.kick.level));
        }
        for wave in &mut self.waves {
            wave.0 += dt / 0.38;
        }
        self.waves.retain(|w| w.0 < 1.4);
        last(&mut self.waves, 4);
        for glint in &mut self.glint {
            *glint *= fade(dt, 0.07);
        }
        if hat {
            for _ in 0..(out.len() / 12).max(1) {
                self.glint[self.rng.below(out.len())] = a.hat.level;
            }
        }
        // The spectrum sculpts the lamp, the kick lights all of it and sends a crest upwards.
        let beat = if a.kick.level > 0.02 { a.kick.level } else { 0.0 };
        for ((led, x), glint) in out.iter_mut().zip(&self.x).zip(&self.glint) {
            let shape = spectrum(a, *x);
            let light = shape.powf(1.7) * (0.75 + 0.25 * beat) + 0.6 * beat.powf(1.4) * (1.0 - 0.4 * x);
            let crest: f64 = self.waves.iter().map(|(at, strength)| strength * (1.0 - at / 1.4) * bump(*x, *at, 0.15)).sum();
            let colour = ink.paint(ink.spread * (1.3 * x + 0.35 * shape) + 0.16 * crest.clamp(0.0, 1.0));
            let white = (0.3 * crest + 0.7 * glint + 0.25 * a.snare.level * x).clamp(0.0, 0.85);
            *led = dim(whiten(colour, white), (light + 0.7 * crest + 0.5 * glint).clamp(0.0, 1.0));
        }
    }
}

struct Spectrum {
    x: Vec<f64>,
    trail: Vec<f64>,
}

impl Effect for Spectrum {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let (shape, end) = (|i: usize| spectrum(a, self.x[i]), out.len() - 1);
        for (i, led) in out.iter_mut().enumerate() {
            let beside = shape(i.saturating_sub(1)).max(shape((i + 1).min(end)));
            let shape = (1.1 * shape(i).max(0.85 * beside)).clamp(0.0, 1.0); // bolder bars
            self.trail[i] = shape.max(self.trail[i] * fade(dt, 0.6));
            // Loud bands shine and lean towards another colour, and each one leaves an afterglow.
            let body = dim(ink.paint(ink.spread * (1.8 * self.x[i] + 0.5 * shape)), shape.powf(1.25));
            let echo = dim(ink.paint(ink.spread * 1.8 * self.x[i] + 0.35), 0.4 * self.trail[i].powf(1.8));
            *led = brighter(body, echo).map(|v| v + 0.8 * (shape - 0.75).max(0.0));
        }
    }
}

struct Level {
    x: Vec<f64>,
    cap: f64,
    fall: f64,
}

impl Effect for Level {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let [bass, mid, high] = a.levels;
        let loud = (0.55 * bass + 0.25 * mid + 0.1 * high + 0.2 * a.kick.level).min(1.0);
        if loud >= self.cap {
            (self.cap, self.fall) = (loud, 0.0);
        } else {
            // the marker hangs for a moment, then drops
            self.fall += 1.6 * dt;
            self.cap = loud.max(self.cap - self.fall * dt);
        }
        let n = out.len() as f64;
        let marker = ink.paint(ink.spread * 1.4 * self.cap + 0.4).map(|v| 0.45 + 0.55 * v);
        for (led, x) in out.iter_mut().zip(&self.x) {
            let light = ((loud - x) * n / 2.0 + 0.5).clamp(0.03 * on(loud > 0.02), 1.0) * on(loud > 0.01);
            let cap = (1.0 - (x - self.cap).abs() * n / 1.6).clamp(0.0, 1.0) * on(self.cap > 0.04);
            *led = brighter(dim(ink.paint(ink.spread * 1.4 * x), light), dim(marker, cap));
        }
    }
}

struct Burst {
    x: Vec<f64>,
    size: f64,
}

impl Effect for Burst {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let target = (0.65 * a.levels[0] + 0.2 * a.levels[1] + 0.35 * a.kick.level).min(1.0);
        self.size = target.max(self.size * fade(dt, 0.18));
        let n = out.len();
        for (led, x) in out.iter_mut().zip(&self.x) {
            let away = if n > 1 { (x - 0.5).abs() * 2.0 } else { *x };
            let light = ((self.size - away) * n as f64 / 4.0 + 0.4).clamp(0.0, 1.0) * on(self.size > 0.02);
            let core = bump(away, 0.0, 0.35) * a.snare.level * 0.5 * on(light > 0.0);
            let colour = ink.paint(ink.spread * (1.5 * away - 0.5 * self.size));
            *led = colour.map(|v| v * light * (1.0 - 0.45 * away) + core);
        }
    }
}

struct Wave {
    at: f64,
    way: f64, // 1 up, -1 down
    strength: f64,
    colour: f64,
}

struct Ripple {
    x: Vec<f64>,
    rng: Rng,
    hits: Hits,
    waves: Vec<Wave>,
}

impl Ripple {
    fn new(n: usize, seed: Option<u64>) -> Ripple {
        Ripple { x: heights(n), rng: Rng::new(seed), hits: Hits::default(), waves: vec![] }
    }
}

impl Effect for Ripple {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let [kick, snare, _] = self.hits.struck(a);
        if kick {
            self.waves.push(Wave { at: -0.05, way: 1.0, strength: a.kick.level, colour: self.rng.unit() * 0.5 });
        }
        if snare {
            self.waves.push(Wave { at: 1.05, way: -1.0, strength: 0.8 * a.snare.level, colour: 0.5 + self.rng.unit() * 0.4 });
        }
        for wave in &mut self.waves {
            wave.at += wave.way * dt / 0.5;
        }
        let bed = (0.04 + 0.26 * a.levels[1]) * on(a.loudness > 0.02);
        for (led, x) in out.iter_mut().zip(&self.x) {
            *led = dim(ink.paint(ink.spread * x), bed);
            for wave in &self.waves {
                let behind = (wave.at - x) * wave.way;
                let shape = if behind > 0.0 { (-behind / 0.2).exp() } else { bump(behind, 0.0, 0.05) };
                let left = 1.0 - 0.5 * if wave.way > 0.0 { wave.at } else { 1.0 - wave.at };
                let light = (1.2 * shape * wave.strength * left).clamp(0.0, 1.0);
                *led = brighter(*led, dim(ink.paint(wave.colour + 0.12 * behind), light));
            }
        }
        self.waves.retain(|w| -0.9 < w.at && w.at < 1.9);
        last(&mut self.waves, 8);
    }
}

struct Flow {
    smoke: Vec<Rgb>,
    owed: f64,
}

impl Flow {
    const DETAIL: usize = 4;
}

impl Effect for Flow {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.owed += dt / 0.9 * self.smoke.len() as f64 * (0.8 + 0.6 * a.intensity);
        let steps = (self.owed as usize).min(self.smoke.len());
        self.owed %= 1.0;
        for puff in &mut self.smoke {
            *puff = dim(*puff, fade(dt, 1.1));
        }
        let light = (0.75 * a.loudness.powf(1.5) + 0.5 * a.kick.level.powi(2)).min(1.0);
        self.smoke.rotate_right(steps);
        self.smoke[..steps].fill(dim(whiten(ink.paint(ink.spread * 2.2 * a.pitch), 0.4 * a.hat.level), light));
        for (led, puffs) in out.iter_mut().zip(self.smoke.as_chunks::<{ Self::DETAIL }>().0) {
            *led = [0, 1, 2].map(|c| puffs.iter().map(|p| p[c]).sum::<f64>() / Self::DETAIL as f64);
        }
    }
}

pub struct Fire {
    rng: Rng,
    heat: Vec<f64>,
    owed: f64,
}

impl Fire {
    const DETAIL: usize = 2;

    pub fn new(n: usize, rng: Rng) -> Fire {
        Fire { rng, heat: vec![0.0; n * Self::DETAIL], owed: 0.0 }
    }

    pub fn burn(&mut self, fuel: f64, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.owed = (self.owed + dt * 60.0).min(6.0);
        let size = self.heat.len();
        while self.owed >= 1.0 {
            self.owed -= 1.0;
            let most = (0.055 - 0.03 * fuel.min(1.0)) * 24.0 / out.len() as f64;
            for heat in &mut self.heat {
                *heat = (*heat - self.rng.unit() * most).clamp(0.0, 1.0);
            }
            for i in (0..size).rev() {
                // heat drifts upwards and spreads
                self.heat[i] = 0.2 * self.heat[i] + 0.45 * self.heat[i.saturating_sub(1)] + 0.35 * self.heat[i.saturating_sub(2)];
            }
            if self.rng.unit() < 0.25 + 0.75 * fuel {
                let spot = self.rng.below((size / 8).max(2));
                self.heat[spot] = (self.heat[spot] + fuel * (0.5 + 0.5 * self.rng.unit())).min(1.0);
            }
        }
        for (led, part) in out.iter_mut().zip(self.heat.as_chunks::<{ Self::DETAIL }>().0) {
            let heat = part.iter().sum::<f64>() / Self::DETAIL as f64;
            let white = (heat - 0.8).clamp(0.0, 0.2);
            *led = ink.paint(ink.spread * 1.8 * heat).map(|v| v * heat.powf(1.4) + white);
        }
    }
}

impl Effect for Fire {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let fuel = 0.7 * a.levels[0] + 0.5 * a.kick.level + 0.25 * a.levels[1];
        self.burn(fuel.max(0.35 * on(a.loudness > 0.01)), dt, ink, out); // keep a small flame in quiet parts
    }
}

struct Sparks {
    x: Vec<f64>,
    rng: Rng,
    hits: Hits,
    light: Vec<f64>,
    tone: Vec<f64>,
}

impl Sparks {
    fn new(n: usize, seed: Option<u64>) -> Sparks {
        Sparks { x: heights(n), rng: Rng::new(seed), hits: Hits::default(), light: vec![0.0; n], tone: vec![0.0; n] }
    }
}

impl Effect for Sparks {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let ([_, snare, hat], n) = (self.hits.struck(a), out.len());
        for light in &mut self.light {
            *light *= fade(dt, 0.22);
        }
        let wanted = a.levels[2] * dt * 14.0 + 1.5 * on(hat) + 4.0 * on(snare);
        for _ in 0..self.rng.poisson(wanted * n as f64 / 24.0).min(n) {
            let spot = self.rng.below(n);
            self.light[spot] = 0.7 + 0.3 * self.rng.unit();
            self.tone[spot] = self.rng.unit();
        }
        let bed = 0.4 * a.levels[0].powf(1.5) + 0.2 * a.kick.level;
        for (i, led) in out.iter_mut().enumerate() {
            let (x, light) = (self.x[i], self.light[i]);
            let spark = dim(whiten(ink.paint(self.tone[i]), 0.45 * light * light), light.powf(1.5));
            *led = brighter(dim(ink.paint(ink.spread * x), bed * (1.0 - 0.35 * x)), spark);
        }
    }
}

struct Bounce {
    x: Vec<f64>,
    hits: Hits,
    trail: Vec<Rgb>,
    since: f64,
}

impl Bounce {
    fn new(n: usize) -> Bounce {
        Bounce { x: heights(n), hits: Hits::default(), trail: vec![[0.0; 3]; n], since: 0.0 }
    }
}

impl Effect for Bounce {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.since = if self.hits.struck(a)[0] { 0.0 } else { self.since + dt };
        let phase = if a.bpm > 0.0 { a.position.rem_euclid(1.0) } else { (self.since / 0.5).min(1.0) };
        let height = 4.0 * phase * (1.0 - phase) * (0.4 + 0.6 * (1.3 * a.intensity).min(1.0));
        let awake = (4.0 * a.intensity).min(1.0);
        let (colour, ground) = (ink.paint(ink.spread * 1.5 * height), ink.paint(0.45));
        for ((led, x), trail) in out.iter_mut().zip(&self.x).zip(&mut self.trail) {
            let ball = bump(*x, 0.04 + 0.92 * height, 0.075) * awake;
            *trail = brighter(dim(*trail, fade(dt, 0.13)), dim(colour, ball));
            let splash = bump(*x, 0.0, 0.12 + 0.35 * a.kick.level) * a.kick.level * 0.7;
            *led = brighter(*trail, dim(ground, splash)).map(|v| v + 0.3 * ball * a.snare.level);
        }
    }
}

/// Three slow waves on top of each other, 0 to 1.
pub fn veil(x: f64, t: f64) -> f64 {
    ((4.1 * x + 1.1 * t).sin() + (7.3 * x - 1.7 * t + 1.0).sin() + (2.3 * x + 0.6 * t + 4.0).sin()) / 6.0 + 0.5
}

struct Aurora {
    x: Vec<f64>,
    time: f64,
}

impl Aurora {
    fn new(n: usize, seed: Option<u64>) -> Aurora {
        Aurora { x: heights(n), time: Rng::new(seed).unit() * 100.0 }
    }
}

impl Effect for Aurora {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.time += dt * (0.35 + 0.9 * a.intensity);
        let t = self.time;
        let life = (0.2 + 0.9 * a.levels[1] + 0.3 * a.levels[0]).min(1.0) * (6.0 * a.loudness).min(1.0);
        for (led, x) in out.iter_mut().zip(&self.x) {
            let veil = veil(*x, t);
            let light = (veil.powf(1.8) * life + 0.18 * a.kick.level * veil).clamp(0.0, 1.0);
            let sway = 0.25 * (1.9 * x - 0.5 * t).sin() + 0.08 * t;
            *led = dim(ink.paint(ink.spread * (x + sway)), light);
        }
    }
}

struct Flash {
    hits: Hits,
    since: f64,
}

impl Effect for Flash {
    fn draw(&mut self, a: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        const HOLD: f64 = 0.07;
        self.since = if self.hits.struck(a)[0] { 0.0 } else { self.since + dt };
        let light = if self.since < HOLD { 1.0 } else { ((HOLD - self.since) / 0.03).exp() };
        out.fill(dim(ink.paint(0.0), if light > 0.01 { light } else { 0.0 }));
    }
}

/// Picks an effect that suits the music and changes it on a beat now and then.
pub struct Director {
    rng: Rng,
    current: &'static str,
    age: f64,
    kicks: u64,
    drops: u64,
}

impl Director {
    const MOODS: [&[&'static str]; 3] = [
        &["aurora", "flow", "sparks"],
        &["fusion", "spectrum", "bounce", "level", "flow"],
        &["fusion", "ripple", "pulse", "burst", "fire"],
    ];

    pub fn new(seed: Option<u64>) -> Director {
        Director { rng: Rng::new(seed), current: "fusion", age: 0.0, kicks: 0, drops: 0 }
    }

    pub fn choose(&mut self, a: &Heard, dt: f64) -> &'static str {
        self.age += dt;
        let (on_beat, drop) = (a.kick.count != self.kicks, a.drops != self.drops);
        (self.kicks, self.drops) = (a.kick.count, a.drops);
        if (drop && self.age > 6.0) || (self.age > 25.0 && on_beat) || self.age > 45.0 {
            let mood = if drop || a.intensity > 0.55 { 2 } else { (a.intensity > 0.3) as usize };
            let others: Vec<_> = Self::MOODS[mood].iter().filter(|e| **e != self.current).collect();
            self.current = others[self.rng.below(others.len())];
            self.age = 0.0;
        }
        self.current
    }
}
