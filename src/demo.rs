//! A short made-up drum loop, used to draw the effect previews and by the tests.
use std::f64::consts::TAU;
use std::sync::OnceLock;

use crate::analysis::{Analyser, HOPS_PER_SECOND, Heard, SILENCE, WINDOW};
use crate::colour::Colour;
use crate::rng::Rng;
use crate::settings::{Look, Page};
use crate::stage::Stage;

pub const RATE: u32 = 48000;
pub const WIDTH: usize = 60; // frames in a preview, two seconds of them
pub const HEIGHT: usize = 24; // LEDs
const FPS: f64 = 30.0;
const SCENE_STEP: usize = 4; // effects without sound move more slowly, so their picture covers more time

/// Kick on every beat, snare on two and four, hi-hats in between, over a bass and a chord.
pub fn beat(seconds: f64, bpm: f64, seed: u64) -> Vec<f32> {
    let (mut rng, length, mut before) = (Rng::new(Some(seed)), 60.0 / bpm, 0.0);
    (0..(seconds * RATE as f64) as usize)
        .map(|i| {
            let t = i as f64 / RATE as f64;
            let since = t % length;
            let kick = 0.7 * (TAU * (50.0 * since + 4.0 * (1.0 - (-since / 0.03).exp()))).sin() * (-since / 0.09).exp();
            let noise = rng.normal();
            let snare = 0.22 * noise * (-(t - length).rem_euclid(2.0 * length) / 0.05).exp();
            let hat = 0.07 * (noise - before) * (-(t - length / 2.0).rem_euclid(length) / 0.02).exp();
            before = noise;
            let note = 2.0_f64.powf(((t / length / 2.0).floor() % 4.0) / 4.0);
            let chord: f64 = [330.0, 495.0, 660.0, 990.0].iter().map(|f| 0.05 * (TAU * f * note * t).sin()).sum();
            ((kick + snare + hat + 0.10 * (TAU * 82.0 * t).sin() + chord) * 0.7) as f32
        })
        .collect()
}

/// Hands over the windows a frame would get at this time, one for every 10 ms of sound.
pub fn windows(sound: &[f32], second: f64, fps: f64, mut each: impl FnMut(&[f32])) {
    let hop = RATE as usize / HOPS_PER_SECOND;
    let at = |second: f64| (second * HOPS_PER_SECOND as f64).round_ties_even() as usize;
    for i in at(second - 1.0 / fps)..at(second) {
        if let Some(window) = sound.get(i * hop..i * hop + WINDOW) {
            each(window);
        }
    }
}

/// What the analysis knows at every frame of some sound.
pub fn moments_of(sound: &[f32], frames: usize) -> Vec<Heard> {
    let sound: Vec<f32> = std::iter::repeat_n(0.0, WINDOW).chain(sound.iter().copied()).collect();
    let mut analyser = Analyser::new(RATE);
    (1..=frames)
        .map(|i| {
            windows(&sound, i as f64 / FPS, FPS, |w| analyser.step(w));
            analyser.heard.clone()
        })
        .collect()
}

pub fn moments() -> &'static [Heard] {
    static MOMENTS: OnceLock<Vec<Heard>> = OnceLock::new();
    MOMENTS.get_or_init(|| moments_of(&beat(6.0, 120.0, 1), 179))
}

/// Some seconds of a look as raw RGB: one column per frame, top LED first.
pub fn preview(look: &Look, cover: Option<&[Colour]>) -> Vec<u8> {
    let mode = if look.mode == "auto" { "fusion" } else { look.mode };
    let look = Look { mode, brightness: 1.0, glow: false, ..look.clone() };
    let mut stage = Stage::new(HEIGHT, Some(4));
    let mut draw = |a: &Heard| stage.draw(a, 1.0 / FPS, &look, cover, 0.0, false);
    let (frames, step): (Vec<_>, usize) = match look.page {
        Page::Sound => (moments().iter().map(draw).collect(), 1),
        Page::Effects => ((0..(WIDTH + 20) * SCENE_STEP).map(|_| draw(&SILENCE)).collect(), SCENE_STEP),
    };
    let shown: Vec<_> = frames[frames.len() - WIDTH * step..].iter().step_by(step).collect();
    (0..HEIGHT).rev().flat_map(|led| shown.iter().flat_map(move |frame| frame[led])).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::effects::{Director, SOUND};
    use crate::json::Json;
    use crate::scenes::SCENES;

    type Frames = Vec<Vec<[u8; 3]>>;

    fn look(page: Page, mode: &'static str) -> Look {
        Look { mode, ..Look::new(page) }
    }

    fn play(leds: usize, look: &Look, quiet: f64, flip: bool) -> Frames {
        let mut stage = Stage::new(leds, Some(3));
        moments()[..150].iter().map(|a| stage.draw(a, 1.0 / 30.0, look, None, quiet, flip)).collect()
    }

    fn run(leds: usize, seconds: usize, look: &Look) -> Frames {
        let mut stage = Stage::new(leds, Some(3));
        (0..seconds * 30).map(|_| stage.draw(&SILENCE, 1.0 / 30.0, look, None, 0.0, false)).collect()
    }

    fn brightest(frames: &[Vec<[u8; 3]>]) -> u8 {
        *frames.iter().flatten().flatten().max().unwrap()
    }

    fn change(a: &[[u8; 3]], b: &[[u8; 3]]) -> u8 {
        a.iter().flatten().zip(b.iter().flatten()).map(|(a, b)| a.abs_diff(*b)).max().unwrap()
    }

    fn jump(frames: &Frames) -> u8 {
        frames.windows(2).map(|w| change(&w[0], &w[1])).max().unwrap()
    }

    #[test]
    fn every_effect_on_every_size() {
        for leds in [1, 3, 24, 200] {
            for effect in &SOUND {
                let frames = play(leds, &look(Page::Sound, effect.key), 0.0, false);
                assert!(brightest(&frames) > if leds > 1 { 100 } else { 50 }, "{} {leds}", effect.key); // it does light up
                assert!(jump(&frames) > 20, "{} {leds}", effect.key); // and moves
            }
            for effect in &SCENES {
                let frames = run(leds, 12, &look(Page::Effects, effect.key));
                assert!(brightest(&frames) > 100, "{} {leds}", effect.key);
                let most = frames.iter().map(|f| change(f, &frames[0])).max().unwrap();
                assert!(if effect.still { most == 0 } else { most > 60 }, "{} {leds}: {most}", effect.key);
            }
        }
    }

    #[test]
    fn flip_and_brightness() {
        let level = look(Page::Sound, "level");
        let (normal, mut flipped) = (play(24, &level, 0.0, false), play(24, &level, 0.0, true));
        flipped.iter_mut().for_each(|f| f.reverse());
        assert_eq!(normal, flipped);
        assert!(brightest(&play(24, &Look { brightness: 0.2, ..level }, 0.0, false)) <= 52);
    }

    #[test]
    fn smooth_softens_flashes() {
        let pulse = look(Page::Sound, "pulse");
        let hard = jump(&play(24, &pulse, 0.0, false));
        assert!(jump(&play(24, &Look { smooth: 1.0, ..pulse }, 0.0, false)) < hard / 2);
    }

    #[test]
    fn idle_glow() {
        for (glow, expected) in [(false, 0..=3), (true, 80..=150)] {
            let (mut stage, look) = (Stage::new(24, Some(1)), Look { glow, ..Look::new(Page::Sound) });
            let frames: Frames = (0..300).map(|_| stage.draw(&SILENCE, 1.0 / 30.0, &look, None, 10.0, false)).collect();
            assert!(expected.contains(&brightest(&frames[299..])), "{glow}");
        }
    }

    #[test]
    fn auto_changes_effect() {
        let (mut director, mut seen) = (Director::new(Some(1)), vec![]);
        for _ in 0..20 {
            seen.extend(moments().iter().map(|a| director.choose(a, 1.0 / 30.0)));
        }
        seen.sort();
        seen.dedup();
        assert!(seen.len() > 2 && seen.iter().all(|key| SOUND.iter().any(|e| e.key == *key)), "{seen:?}");
    }

    #[test]
    fn no_harsh_flashing() {
        for effect in &SCENES {
            let light: Vec<f64> = run(24, 30, &look(Page::Effects, effect.key))
                .iter()
                .map(|f| f.iter().map(|led| *led.iter().max().unwrap() as f64).sum::<f64>() / 24.0)
                .collect();
            assert!(light.windows(2).all(|w| (w[1] - w[0]).abs() < 45.0), "{}", effect.key);
        }
    }

    #[test]
    fn still_effects() {
        let whole = |changes: &str| {
            let mut look = Look::new(Page::Effects);
            for (key, value) in Json::parse(changes.as_bytes()).unwrap().object().unwrap() {
                look.set(key, value);
            }
            run(24, 1, &look).pop().unwrap()
        };
        for (mode, bright, dark) in [("horizon", 0, 23), ("crown", 23, 0), ("halo", 12, 0), ("ends", 0, 12), ("beads", 1, 0)] {
            let lamp = whole(&format!(r#"{{"mode": "{mode}", "palette": "red"}}"#));
            assert!(lamp[bright].iter().max() > Some(&200) && lamp[dark].iter().max() < Some(&12), "{mode}");
        }
        let blocks = |spread: &str| {
            whole(&format!(r##"{{"mode": "blocks", "palette": "custom", "custom": ["#ff0000", "#00ff00", "#0000ff"], "spread": {spread}}}"##))
        };
        let wanted: Vec<[u8; 3]> = (0..24).map(|i| [[255, 0, 0], [0, 255, 0], [0, 0, 255]][i / 8]).collect();
        assert!(change(&blocks("0.5"), &wanted) < 12);
        assert!(blocks("0").windows(2).all(|w| w[0] == w[1]));
    }

    #[test]
    fn painted() {
        let (red, black, blue) = (Colour([255, 0, 0]), Colour([0; 3]), Colour([0, 0, 255]));
        let painted = [vec![red; 12], vec![black; 11], vec![blue]].concat();
        for leds in [24, 48, 6, 1] {
            // a light with another number of LEDs shows the same picture
            let lamp = run(leds, 1, &Look { painted: painted.clone(), palette: "green", ..look(Page::Effects, "painted") }).pop().unwrap();
            assert_eq!(lamp[0], [255, 0, 0]);
            assert!(lamp.iter().all(|led| led[1] == 0)); // the palette plays no part
            assert!(leds < 24 || lamp[leds - 1] == [0, 0, 255]);
        }
    }

    #[test]
    fn speed() {
        let travel = |speed: f64| {
            let frames = run(24, 12, &Look { speed, ..look(Page::Effects, "fade") });
            frames.windows(2).flat_map(|w| w[0].iter().flatten().zip(w[1].iter().flatten())).map(|(a, b)| a.abs_diff(*b) as u64).sum::<u64>()
        };
        assert!(travel(3.0) > 4 * travel(0.2));
    }

    #[test]
    fn previews_of_everything() {
        for (page, effects) in [(Page::Sound, &SOUND[..]), (Page::Effects, &SCENES[..])] {
            for effect in effects {
                let picture = preview(&look(page, effect.key), None);
                assert_eq!(picture.len(), WIDTH * HEIGHT * 3);
                assert!(picture.iter().max() > Some(&100), "{}", effect.key);
            }
        }
        assert_eq!(preview(&look(Page::Sound, "auto"), None), preview(&look(Page::Sound, "fusion"), None));
    }

    /// Also between the pages, where the old effect is still fading out while the new page has other settings.
    #[test]
    fn every_change_of_effect() {
        let all: Vec<Look> = SOUND.iter().map(|e| look(Page::Sound, e.key)).chain(SCENES.iter().map(|e| look(Page::Effects, e.key))).collect();
        for from in &all {
            for to in &all {
                let (mut stage, mut frames) = (Stage::new(5, Some(1)), vec![]);
                for i in 0..24 {
                    frames.push(stage.draw(&moments()[20 + i], 1.0 / 30.0, if i < 8 { from } else { to }, None, 0.0, false));
                }
                assert_eq!(stage.key(), to.mode);
                assert!(frames.len() == 24 && brightest(&frames[..8]) > 0, "{} to {}", from.mode, to.mode);
            }
        }
    }

    #[test]
    fn a_painting_stays_while_it_fades_out() {
        let painted = Look { painted: vec![Colour([255, 0, 0]); 24], ..look(Page::Effects, "painted") };
        let mut stage = Stage::new(24, Some(1));
        stage.draw(&SILENCE, 1.0 / 30.0, &painted, None, 0.0, false);
        let frame = stage.draw(&SILENCE, 1.0 / 30.0, &look(Page::Sound, "pulse"), None, 0.0, false);
        assert!(frame.iter().all(|led| led[0] > 200 && led[1] == 0), "{frame:?}");
    }

    #[test]
    fn names_are_not_shared() {
        assert!(SCENES.iter().all(|s| s.key != "auto" && s.key != "flash" && SOUND.iter().all(|e| e.key != s.key)));
    }
}
