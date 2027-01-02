//! Runs the chosen effect and turns its picture into the bytes for each LED.
use crate::analysis::Heard;
use crate::colour::{Colour, Ink, Rgb, map2};
use crate::effects::{About, Director, Effect, FLASH, SOUND, brighter, dim, fade, heights};
use crate::scenes::SCENES;
use crate::settings::{Look, Page};

const CROSSFADE: f64 = 0.4;

/// What the lamp shows during the delay test: white flashes on the kicks and nothing else.
pub fn delay_test(look: &Look) -> Look {
    Look { mode: FLASH.key, palette: "white", sensitivity: 1.0, brightness: 1.0, smooth: 0.0, glow: false, ..look.clone() }
}

fn effect(key: &str) -> &'static About {
    SOUND.iter().chain(&SCENES).find(|e| e.key == key).unwrap_or(&FLASH)
}

pub struct Stage {
    seed: Option<u64>,
    x: Vec<f64>,
    ink: Ink,
    director: Director,
    about: Option<&'static About>,
    effect: Option<Box<dyn Effect>>,
    leaving: Option<Box<dyn Effect>>,
    blend: f64,
    last: Vec<Rgb>,
    glow: f64,
    time: f64,
    pub kicks: u64,
}

impl Stage {
    pub fn new(leds: usize, seed: Option<u64>) -> Stage {
        Stage {
            seed,
            x: heights(leds),
            ink: Ink::new(0.6),
            director: Director::new(seed),
            about: None,
            effect: None,
            leaving: None,
            blend: 1.0,
            last: vec![[0.0; 3]; leds],
            glow: 0.0,
            time: 0.0,
            kicks: 0,
        }
    }

    /// The effect on the lamp now.
    pub fn key(&self) -> &'static str {
        self.about.map_or("", |e| e.key)
    }

    /// The next frame, bottom LED first. `quiet` is how many seconds nothing has played.
    pub fn draw(&mut self, a: &Heard, dt: f64, look: &Look, cover: Option<&[Colour]>, quiet: f64, flip: bool) -> Vec<[u8; 3]> {
        let (n, ink) = (self.x.len(), &mut self.ink);
        self.time += dt;
        ink.set(look.colours(cover), dt);
        let pace = if look.page == Page::Effects { dt * look.speed } else { dt };
        ink.spread = look.spread;
        if !look.painted.is_empty() && ink.painted != look.painted {
            // The Sound page has no painting, but the last one may still be fading out.
            ink.painted.clone_from(&look.painted);
        }
        let key = if look.mode == "auto" { self.director.choose(a, dt) } else { look.mode };
        let about = effect(key);
        if self.about.is_none_or(|e| e.key != key) {
            self.about = Some(about);
            self.leaving = self.effect.replace((about.make)(n, self.seed));
            self.blend = if self.leaving.is_some() { 0.0 } else { 1.0 };
        }
        let kicks = a.kick.count.saturating_sub(self.kicks);
        self.kicks = a.kick.count;
        ink.phase = (ink.phase + look.drift * (0.04 * pace + 0.18 * kicks as f64 * about.jump)).rem_euclid(1.0);

        let mut rgb = vec![[0.0; 3]; n];
        if let Some(effect) = &mut self.effect {
            effect.draw(a, pace, ink, &mut rgb);
        }
        if let Some(leaving) = &mut self.leaving {
            self.blend = (self.blend + dt / CROSSFADE).min(1.0);
            let mut old = vec![[0.0; 3]; n];
            leaving.draw(a, pace, ink, &mut old);
            for (new, old) in rgb.iter_mut().zip(old) {
                *new = map2(*new, old, |new, old| old.clamp(0.0, 1.0) + (new.clamp(0.0, 1.0) - old.clamp(0.0, 1.0)) * self.blend);
            }
            if self.blend >= 1.0 {
                self.leaving = None;
            }
        }

        let resting = look.glow && quiet > 2.0;
        let (target, seconds) = if resting { (1.0, 0.8) } else { (0.0, 0.2) };
        self.glow += (target - self.glow) * (1.0 - fade(dt, seconds));
        let mut out = Vec::with_capacity(n);
        for (i, led) in rgb.iter_mut().enumerate() {
            *led = led.map(|v| v.clamp(0.0, 1.0));
            if self.glow > 0.004 {
                let breath = 0.45 + 0.12 * (self.time * 0.9 + 2.5 * self.x[i]).sin();
                *led = brighter(*led, dim(ink.paint(ink.spread * self.x[i]), breath * self.glow));
            }
            if look.smooth > 0.0 {
                *led = map2(*led, self.last[i], |new, last| {
                    let seconds = if new > last { 0.15 } else { 0.5 } * look.smooth;
                    last + (new - last) * (1.0 - fade(dt, seconds))
                });
            }
            out.push(led.map(|v| (v * look.brightness * 255.0 + 0.5) as u8));
        }
        self.last = rgb;
        if flip {
            out.reverse();
        }
        out
    }
}
