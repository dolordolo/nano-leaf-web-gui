//! Light effects that run by themselves. No sound is involved, only time.
//!
//! dt is already scaled by the speed setting. To add one, write a function that gives the colour of one LED, or a
//! type that implements Effect if it has to remember something, and list it in SCENES.
use std::f64::consts::{PI, TAU};

use crate::analysis::Heard;
use crate::colour::{Ink, Rgb, STEPS};
use crate::effects::{About, Effect, Fire, about, brighter, bump, dim, fade, heights, veil, whiten};
use crate::rng::Rng;

macro_rules! simple {
    ($show:expr) => {
        |n, _| Box::new(Simple { x: heights(n), time: 0.0, show: $show })
    };
}

macro_rules! shaped {
    ($shape:expr) => {
        |n, _| Box::new(Shaped::new(n, $shape))
    };
}

pub static SCENES: [About; 19] = [
    moving("waves", "Waves", "Soft waves of light roll up the lamp", simple!(waves)),
    moving("stream", "Stream", "The colors stream up the lamp", simple!(|x, t, ink| ink.paint(1.4 * ink.spread * x - 0.11 * t))),
    moving("breathe", "Breathe", "Swells and dims like slow breathing", simple!(breathe)),
    moving("fade", "Fade", "The whole lamp drifts from color to color", simple!(|_, t, ink| ink.paint(0.05 * t))),
    moving("northern", "Northern lights", "Slow curtains of light", |n, seed| {
        Box::new(Simple { x: heights(n), time: Rng::new(seed).unit() * 100.0, show: northern })
    }),
    moving("lava", "Lava", "Blobs rise, sink and melt together", |n, seed| Box::new(Lava::new(n, seed))),
    moving("tide", "Tide", "Light rises and sinks like the sea", |n, _| Box::new(Tide { x: heights(n), time: 0.0 })),
    moving("fireplace", "Fireplace", "Flames that burn by themselves", |n, seed| Box::new(Fireplace::new(n, seed))),
    moving("comet", "Comet", "A comet climbs with a glowing tail", simple!(comet)),
    moving("stars", "Stars", "Stars fade in and out", |n, seed| Box::new(Stars::new(n, seed))),
    moving("rain", "Rain", "Drops fall and splash at the bottom", |n, seed| Box::new(Rain::new(n, seed))),
    About { own_colours: true, ..still("painted", "Painted", "Paint every light yourself", |_, _| Box::new(Painted)) },
    still("steady", "Steady", "Your colors blended along the lamp", shaped!(|_| 1.0)),
    still("blocks", "Blocks", "Your colors in solid bands", |_, _| Box::new(Blocks)),
    still("horizon", "Horizon", "Bright at the bottom, dark at the top", shaped!(|x| 0.01 + (1.0 - x).powf(2.2))),
    still("crown", "Crown", "Bright at the top, like a reading light", shaped!(|x| 0.01 + ((x - 0.45) / 0.35).clamp(0.0, 1.0).powf(1.6))),
    still("halo", "Halo", "Bright in the middle, dark at the ends", shaped!(|x| 0.01 + bump(x, 0.5, 0.2))),
    still("ends", "Two ends", "Light at the top and bottom only", shaped!(|x| 0.01 + bump(x, 0.0, 0.17) + bump(x, 1.0, 0.17))),
    still("beads", "Beads", "Small lights with dark gaps", |n, _| Box::new(Shaped { x: heights(n), light: beads(n) })),
];

const fn moving(key: &'static str, name: &'static str, hint: &'static str, make: fn(usize, Option<u64>) -> Box<dyn Effect>) -> About {
    About { jump: 0.0, ..about(key, name, hint, make) }
}

const fn still(key: &'static str, name: &'static str, hint: &'static str, make: fn(usize, Option<u64>) -> Box<dyn Effect>) -> About {
    About { still: true, ..moving(key, name, hint, make) }
}

/// An effect where the colour of an LED only depends on its height and the time.
struct Simple {
    x: Vec<f64>,
    time: f64,
    show: fn(f64, f64, &Ink) -> Rgb,
}

impl Effect for Simple {
    fn draw(&mut self, _: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.time += dt;
        for (led, x) in out.iter_mut().zip(&self.x) {
            *led = (self.show)(*x, self.time, ink);
        }
    }
}

fn breathe(x: f64, t: f64, ink: &Ink) -> Rgb {
    let swell = 0.5 - 0.5 * (TAU * (t / 7.0 + 0.15)).cos();
    dim(ink.paint(ink.spread * x + 0.02 * t), 0.05 + 0.95 * swell.powf(1.7))
}

fn waves(x: f64, t: f64, ink: &Ink) -> Rgb {
    let big = 0.5 + 0.5 * (TAU * (1.3 * x - t / 4.2)).sin();
    let small = 0.5 + 0.5 * (TAU * (2.7 * x - t / 2.9) + 1.0).sin();
    dim(ink.paint(ink.spread * (x + 0.3 * big)), 0.07 + 0.78 * big.powf(2.2) + 0.3 * small.powi(3) * big)
}

fn northern(x: f64, t: f64, ink: &Ink) -> Rgb {
    let t = 0.7 * t;
    let sway = 0.25 * (1.9 * x - 0.5 * t).sin() + 0.05 * t;
    dim(ink.paint(ink.spread * (x + sway)), 0.03 + 1.05 * veil(x, t).powi(2))
}

fn comet(x: f64, t: f64, ink: &Ink) -> Rgb {
    let turn = t / 2.8; // seconds from one comet to the next
    let mut rgb = dim(ink.paint(ink.spread * x), 0.03);
    for number in [turn.floor() - 1.0, turn.floor()] {
        // the last tail is still fading
        if number >= 0.0 {
            let behind = 1.25 * (turn - number) - 0.08 - x;
            let light = if behind > 0.0 { (-behind / 0.24).exp() } else { bump(behind, 0.0, 0.045) };
            let colour = ink.paint(0.31 * number + 0.5 * ink.spread * behind);
            rgb = brighter(rgb, colour.map(|v| v * light + 0.6 * bump(behind, 0.0, 0.05)));
        }
    }
    rgb
}

struct Tide {
    x: Vec<f64>,
    time: f64,
}

impl Effect for Tide {
    fn draw(&mut self, _: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.time += dt;
        let (t, n) = (self.time, out.len().max(6) as f64);
        let level = 0.52 + 0.36 * (TAU * t / 11.0).sin() + 0.05 * (TAU * t / 3.1).sin();
        for (led, x) in out.iter_mut().zip(&self.x) {
            let depth = ((level - x) * n / 3.0 + 0.5).clamp(0.0, 1.0);
            let shimmer = 0.62 + 0.2 * (8.0 * x + 1.3 * t).sin() + 0.14 * (17.0 * x - 1.9 * t).sin();
            let foam = 0.55 * bump(*x, level, 0.05);
            *led = ink.paint(1.3 * ink.spread * x).map(|v| v * (0.02 + depth * shimmer) + foam);
        }
    }
}

struct Lava {
    x: Vec<f64>,
    time: f64,
    start: [f64; 4],
}

impl Lava {
    fn new(n: usize, seed: Option<u64>) -> Lava {
        let mut rng = Rng::new(seed);
        Lava { x: heights(n), time: 0.0, start: std::array::from_fn(|_| rng.unit() * TAU) }
    }
}

impl Effect for Lava {
    fn draw(&mut self, _: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        const PACE: [f64; 4] = [0.21, 0.16, 0.27, 0.12];
        const SIZE: [f64; 4] = [0.11, 0.15, 0.09, 0.13];
        self.time += dt;
        let places: [f64; 4] = std::array::from_fn(|i| 0.5 + 0.52 * (PACE[i] * self.time * 1.6 + self.start[i]).sin());
        for (led, x) in out.iter_mut().zip(&self.x) {
            let field: f64 = (0..4).map(|i| bump(*x, places[i], SIZE[i])).sum();
            let colour = ink.paint(ink.spread * (0.7 * x + 0.6 * field.min(1.0)));
            *led = dim(colour, 0.06 + field.min(1.15).powf(1.6));
        }
    }
}

struct Fireplace {
    fire: Fire,
    time: f64,
}

impl Fireplace {
    fn new(n: usize, seed: Option<u64>) -> Fireplace {
        let mut rng = Rng::new(seed);
        let time = rng.unit() * 100.0;
        Fireplace { fire: Fire::new(n, rng), time }
    }
}

impl Effect for Fireplace {
    fn draw(&mut self, _: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        self.time += dt;
        let t = self.time;
        let bass = 0.72 + 0.16 * (0.9 * t).sin() + 0.12 * (2.3 * t + 1.0).sin() + 0.08 * (5.1 * t + 2.0).sin();
        self.fire.burn((0.7 * bass + 0.125).max(0.35), dt, ink, out);
    }
}

#[derive(Clone)]
struct Star {
    age: f64, // 0 to 1 through its life, 1 is dark
    life: f64,
    tone: f64,
    shine: f64,
}

struct Stars {
    x: Vec<f64>,
    rng: Rng,
    stars: Vec<Star>,
}

impl Stars {
    fn new(n: usize, seed: Option<u64>) -> Stars {
        Stars { x: heights(n), rng: Rng::new(seed), stars: vec![Star { age: 1.0, life: 1.0, tone: 0.0, shine: 0.0 }; n] }
    }
}

impl Effect for Stars {
    fn draw(&mut self, _: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        let mut born = vec![];
        for (i, star) in self.stars.iter_mut().enumerate() {
            star.age = (star.age + dt / star.life).min(1.0);
            if self.rng.unit() < 0.42 * dt && star.age >= 1.0 {
                born.push(i);
            }
        }
        for i in &born {
            (self.stars[*i].age, self.stars[*i].tone) = (0.0, self.rng.unit());
        }
        for i in &born {
            self.stars[*i].life = 1.4 + 2.6 * self.rng.unit();
        }
        for i in &born {
            self.stars[*i].shine = 0.45 + 0.55 * self.rng.unit();
        }
        for ((led, x), star) in out.iter_mut().zip(&self.x).zip(&self.stars) {
            let light = (PI * star.age).sin().powi(2) * star.shine;
            let colour = whiten(ink.paint(1.6 * ink.spread * star.tone), 0.35 * light * light);
            *led = brighter(dim(colour, light), dim(ink.paint(ink.spread * x), 0.045));
        }
    }
}

struct Drop {
    height: f64,
    speed: f64,
    colour: f64,
}

struct Rain {
    x: Vec<f64>,
    rng: Rng,
    drops: Vec<Drop>,
    splash: f64,
    tone: f64,
}

impl Rain {
    fn new(n: usize, seed: Option<u64>) -> Rain {
        let drops = vec![Drop { height: 1.05, speed: 0.9, colour: 0.0 }];
        Rain { x: heights(n), rng: Rng::new(seed), drops, splash: 0.0, tone: 0.0 }
    }
}

impl Effect for Rain {
    fn draw(&mut self, _: &Heard, dt: f64, ink: &Ink, out: &mut [Rgb]) {
        if self.rng.unit() < 1.5 * dt && self.drops.len() < 6 {
            self.drops.push(Drop { height: 1.05, speed: 0.65 + 0.5 * self.rng.unit(), colour: self.rng.unit() });
        }
        self.splash *= fade(dt, 0.22);
        for drop in &mut self.drops {
            let before = drop.height;
            drop.height -= drop.speed * dt;
            if drop.height <= 0.0 && before > 0.0 {
                (self.splash, self.tone) = (1.0, drop.colour);
            }
        }
        for (led, x) in out.iter_mut().zip(&self.x) {
            let mut rgb = dim(ink.paint(ink.spread * x), 0.035);
            for drop in &self.drops {
                let above = x - drop.height;
                let light = if above > 0.0 { (-above / 0.13).exp() } else { bump(above, 0.0, 0.035) };
                let light = (light * (1.0 + 4.0 * drop.height).min(1.0)).clamp(0.0, 1.0);
                rgb = brighter(rgb, dim(ink.paint(1.5 * ink.spread * drop.colour), light));
            }
            let spread = bump(*x, 0.0, 0.05 + 0.16 * (1.0 - self.splash)) * self.splash;
            let splash = ink.paint(1.5 * ink.spread * self.tone).map(|v| (0.75 * v + 0.25) * spread);
            *led = brighter(rgb, splash);
        }
        self.drops.retain(|drop| drop.height > -0.25);
    }
}

/// The palette along the lamp, with some parts dimmed. Without the phase, so the colours stay put.
struct Shaped {
    x: Vec<f64>,
    light: Vec<f64>,
}

impl Shaped {
    fn new(n: usize, shape: fn(f64) -> f64) -> Shaped {
        let x = heights(n);
        let light: Vec<f64> = x.iter().map(|x| shape(*x)).collect();
        let most = light.iter().copied().fold(0.0, f64::max);
        Shaped { x, light: light.iter().map(|v| if most > 0.0 { v / most } else { 1.0 }).collect() }
    }
}

fn beads(n: usize) -> Vec<f64> {
    let lit = |i: usize| (0.25..0.75).contains(&((i as f64 + 0.5) / n as f64 * 6.0 % 1.0));
    let any = (0..n).any(lit);
    (0..n).map(|i| if lit(i) || !any { 1.0 } else { 0.0 }).collect()
}

impl Effect for Shaped {
    fn draw(&mut self, _: &Heard, _: f64, ink: &Ink, out: &mut [Rgb]) {
        for ((led, x), light) in out.iter_mut().zip(&self.x).zip(&self.light) {
            *led = dim(ink.paint(ink.spread * x - ink.phase), *light);
        }
    }
}

struct Blocks;

impl Effect for Blocks {
    fn draw(&mut self, _: &Heard, _: f64, ink: &Ink, out: &mut [Rgb]) {
        // In the middle of the dial, every colour is there once.
        let (bands, n) = ((2.0 * ink.spread * ink.count as f64).round_ties_even().max(1.0) as usize, out.len());
        for (i, led) in out.iter_mut().enumerate() {
            *led = ink.paint((i * bands / n) as f64 / ink.count as f64 - ink.phase + 0.5 / STEPS as f64);
        }
    }
}

struct Painted;

impl Effect for Painted {
    fn draw(&mut self, _: &Heard, _: f64, ink: &Ink, out: &mut [Rgb]) {
        let n = out.len();
        for (i, led) in out.iter_mut().enumerate() {
            *led = ink.painted.get(i * ink.painted.len() / n).map_or([0.0; 3], |c| c.light());
        }
    }
}
