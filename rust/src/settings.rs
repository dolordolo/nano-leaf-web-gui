//! How the light show is set up, and which changes to that make sense.
use crate::colour::{Colour, hex, swatch};
use crate::effects::SOUND;
use crate::json::Json;
use crate::palettes::{PALETTES, find};
use crate::scenes::SCENES;

pub const SPOTS: usize = 24; // places to paint on the lamp, whatever its number of LEDs
pub const MAX_CUSTOM: usize = 6;
pub const NAME_LENGTH: usize = 30;
pub const LIMITS: [(&str, f64, f64); 7] = [
    ("delay", 0.0, 500.0),
    ("sensitivity", 0.4, 2.0),
    ("brightness", 0.05, 1.0),
    ("smooth", 0.0, 1.0),
    ("spread", 0.0, 1.0),
    ("drift", 0.0, 1.0),
    ("speed", 0.1, 3.0),
];

/// What drives the lamp. Each page has its own settings and presets.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Page {
    Sound,
    Effects,
}

impl Page {
    pub fn name(self) -> &'static str {
        match self {
            Page::Sound => "sound",
            Page::Effects => "effects",
        }
    }

    /// The settings it has.
    fn keys(self) -> &'static [&'static str] {
        match self {
            Page::Sound => {
                &["mode", "palette", "custom", "delay", "sensitivity", "brightness", "smooth", "spread", "drift", "idle", "flip", "preset"]
            }
            Page::Effects => &["mode", "palette", "custom", "brightness", "speed", "spread", "drift", "painted", "preset"],
        }
    }

    /// The ones a preset keeps. The delay is found by ear, so it isn't part of one.
    pub fn preset_keys(self) -> &'static [&'static str] {
        match self {
            Page::Sound => &["mode", "palette", "custom", "sensitivity", "brightness", "smooth", "spread", "drift"],
            Page::Effects => &["mode", "palette", "custom", "brightness", "speed", "spread", "drift", "painted"],
        }
    }

    pub fn mode(self, key: &str) -> Option<&'static str> {
        match (self, key) {
            (Page::Sound, "auto") => Some("auto"),
            (Page::Sound, "vu") => Some("level"), // its old name
            (Page::Sound, _) => SOUND.iter().find(|e| e.key == key).map(|e| e.key),
            (Page::Effects, _) => SCENES.iter().find(|e| e.key == key).map(|e| e.key),
        }
    }

    pub fn palette(self, key: &str) -> Option<&'static str> {
        match key {
            "custom" => Some("custom"),
            "cover" if self == Page::Sound => Some("cover"), // the album cover belongs to what is playing
            _ => find(key).map(|p| p.key),
        }
    }
}

/// An effect with its colours and tuning.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub page: Page,
    pub mode: &'static str,    // an effect, or "auto" to let the music choose
    pub palette: &'static str, // a palette, "cover" for the album cover or "custom"
    pub custom: Vec<Colour>,
    pub painted: Vec<Colour>, // bottom to top
    pub delay: f64,           // ms to hold the light back, for Bluetooth headphones
    pub sensitivity: f64,
    pub brightness: f64,
    pub smooth: f64, // 0 is snappy, 1 is soft
    pub speed: f64,
    pub spread: f64, // how much of the palette is on the lamp at once
    pub drift: f64,  // how fast the colours move along
    pub glow: bool,  // softly, when nothing is playing
    pub flip: bool,
    pub preset: String, // name of the preset in use
}

impl Look {
    pub fn new(page: Page) -> Look {
        let common = Look {
            page,
            mode: "fusion",
            palette: "rainbow",
            custom: vec![hex(0xff1e00), hex(0xff8a00), hex(0x8a00ff)],
            painted: vec![],
            delay: 40.0,
            sensitivity: 1.0,
            brightness: 1.0,
            smooth: 0.0,
            speed: 1.0,
            spread: 0.35,
            drift: 0.5,
            glow: false,
            flip: false,
            preset: String::new(),
        };
        if page == Page::Sound {
            return common;
        }
        let painted = swatch(find("sunset").map_or(&[hex(0xff8a00)], |p| p.colours), SPOTS);
        Look { mode: "waves", palette: "sunset", painted, spread: 0.5, drift: 0.3, ..common }
    }

    fn dial(&mut self, key: &str) -> Option<&mut f64> {
        Some(match key {
            "delay" => &mut self.delay,
            "sensitivity" => &mut self.sensitivity,
            "brightness" => &mut self.brightness,
            "smooth" => &mut self.smooth,
            "speed" => &mut self.speed,
            "spread" => &mut self.spread,
            "drift" => &mut self.drift,
            _ => return None,
        })
    }

    /// Takes a change, unless it makes no sense.
    pub fn set(&mut self, key: &str, value: &Json) {
        if !self.page.keys().contains(&key) {
            return;
        }
        if let (Some((_, low, high)), Some(number)) = (LIMITS.iter().find(|l| l.0 == key), value.number()) {
            if let Some(dial) = self.dial(key) {
                *dial = number.clamp(*low, *high);
            }
            return;
        }
        match (key, value) {
            ("mode", Json::Text(mode)) => self.mode = self.page.mode(mode).unwrap_or(self.mode),
            ("palette", Json::Text(palette)) => self.palette = self.page.palette(palette).unwrap_or(self.palette),
            ("idle", Json::Text(idle)) if idle == "glow" || idle == "dark" => self.glow = idle == "glow",
            ("flip", Json::Bool(flip)) => self.flip = *flip,
            ("preset", Json::Text(name)) => self.preset = name.chars().take(NAME_LENGTH).collect(),
            ("custom" | "painted", Json::List(items)) => {
                let colours: Option<Vec<Colour>> = items.iter().map(|c| Colour::parse(c.text()?)).collect();
                match colours {
                    Some(colours) if key == "custom" && (1..=MAX_CUSTOM).contains(&colours.len()) => self.custom = colours,
                    Some(colours) if key == "painted" && colours.len() == SPOTS => self.painted = colours,
                    _ => (),
                }
            }
            _ => (),
        }
    }

    fn get(&self, key: &str) -> Json {
        let list = |colours: &[Colour]| Json::List(colours.iter().map(|c| c.to_string().into()).collect());
        match key {
            "mode" => self.mode.into(),
            "palette" => self.palette.into(),
            "custom" => list(&self.custom),
            "painted" => list(&self.painted),
            "idle" => if self.glow { "glow" } else { "dark" }.into(),
            "flip" => self.flip.into(),
            "preset" => self.preset.as_str().into(),
            _ => self.clone().dial(key).copied().into(),
        }
    }

    pub fn fields(&self, keys: &[&str]) -> Vec<(String, Json)> {
        keys.iter().map(|key| (key.to_string(), self.get(key))).collect()
    }

    pub fn json(&self) -> Json {
        Json::Object(self.fields(self.page.keys()))
    }

    /// The colours to paint with.
    pub fn colours<'a>(&'a self, cover: Option<&'a [Colour]>) -> &'a [Colour] {
        let sunset = || find("sunset").unwrap_or(&PALETTES[0]).colours; // while a song has no cover
        match self.palette {
            "custom" => &self.custom,
            "cover" => cover.filter(|c| !c.is_empty()).unwrap_or_else(sunset),
            key => find(key).map_or_else(sunset, |p| p.colours),
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub page: Page, // the one that drives the lamp
    pub sound: Look,
    pub effects: Look,
}

impl Default for Settings {
    fn default() -> Settings {
        Settings { page: Page::Sound, sound: Look::new(Page::Sound), effects: Look::new(Page::Effects) }
    }
}

impl Settings {
    /// Applies the changes that make sense.
    pub fn merge(&mut self, changes: &Json) {
        for (key, value) in changes.object().into_iter().flatten() {
            match (key.as_str(), value) {
                ("source", Json::Text(page)) if page == "sound" => self.page = Page::Sound,
                ("source", Json::Text(page)) if page == "effects" => self.page = Page::Effects,
                ("effects", Json::Object(fields)) => fields.iter().for_each(|(key, value)| self.effects.set(key, value)),
                _ => self.sound.set(key, value),
            }
        }
    }

    pub fn json(&self) -> Json {
        let mut fields = vec![("source".to_string(), self.page.name().into())];
        fields.extend(self.sound.fields(Page::Sound.keys()));
        fields.push(("effects".to_string(), self.effects.json()));
        Json::Object(fields)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn merged(changes: &str) -> Settings {
        let mut settings = Settings::default();
        settings.merge(&Json::parse(changes.as_bytes()).unwrap());
        settings
    }

    #[test]
    fn only_sensible_changes_count() {
        let found = merged(
            r#"{"delay": 9999, "mode": "nope", "palette": "ocean", "flip": 1, "brightness": null, "x": 1, "sensitivity": true,
                "idle": ["glow"], "custom": ["red"]}"#,
        );
        let mut wanted = Settings::default();
        (wanted.sound.delay, wanted.sound.palette) = (500.0, "ocean");
        assert_eq!(found, wanted);
        assert_eq!(merged(r#"{"mode": "vu"}"#).sound.mode, "level");
        assert_eq!(merged(r##"{"custom": ["#FF0000"]}"##).sound.custom, [hex(0xff0000)]);
        let many = vec![r##""#ff0000""##; 7].join(",");
        assert_eq!(merged(&format!(r#"{{"custom": [{many}]}}"#)), Settings::default());
        assert_eq!(merged(r#"{"custom": []}"#), Settings::default());
    }

    #[test]
    fn each_page_keeps_its_own_settings() {
        let found = merged(
            r#"{"mode": "fire", "speed": 2, "effects": {"mode": "lava", "speed": 9, "palette": "cover", "delay": 300, "brightness": 0.4}}"#,
        );
        assert_eq!((found.sound.mode, found.sound.brightness, found.sound.speed), ("fire", 1.0, 1.0));
        assert_eq!((found.effects.mode, found.effects.speed, found.effects.brightness), ("lava", 3.0, 0.4));
        assert_eq!((found.effects.palette, found.effects.delay), ("sunset", 40.0));
        assert_eq!(merged(r#"{"mode": "lava"}"#).sound.mode, "fusion");
        assert!(found.json().get("speed").is_none() && found.effects.json().get("delay").is_none());
    }

    #[test]
    fn only_a_whole_painting_is_taken() {
        let red = |count: usize| vec![r##""#FF0000""##; count].join(",");
        for wrong in [format!("[{}]", red(23)), format!(r#"[{},"red"]"#, red(23)), r##""#ff0000""##.into(), "[]".into()] {
            assert_eq!(merged(&format!(r#"{{"effects": {{"painted": {wrong}}}}}"#)), Settings::default());
        }
        let found = merged(&format!(r#"{{"effects": {{"painted": [{0}]}}, "painted": [{0}]}}"#, red(24)));
        assert_eq!(found.effects.painted, [hex(0xff0000); 24]);
        assert!(found.sound.painted.is_empty()); // the Sound page has nothing to paint
    }

    #[test]
    fn saved_and_read_again() {
        let changed = merged(r#"{"source": "effects", "idle": "glow", "flip": true, "delay": 120.5, "effects": {"mode": "rain", "preset": "Čau"}}"#);
        let mut again = Settings::default();
        again.merge(&Json::parse(changed.json().pretty().as_bytes()).unwrap());
        assert_eq!(again, changed);
    }
}
