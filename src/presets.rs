//! Presets the person makes: an effect with its colours and tuning under one name.
use crate::json::Json;
use crate::object;
use crate::settings::{Look, NAME_LENGTH, Page};

pub const MOST: usize = 30;

pub struct Preset {
    pub name: String,
    pub look: Look,
}

impl Preset {
    pub fn json(&self) -> Json {
        let mut fields = vec![("name".to_string(), self.name.as_str().into())];
        fields.extend(self.look.fields(self.look.page.preset_keys()));
        Json::Object(fields)
    }
}

/// Only well-formed presets, each with a name of its own and every setting filled in.
pub fn cleaned(presets: Option<&Json>, page: Page) -> Vec<Preset> {
    let mut result: Vec<Preset> = vec![];
    for preset in presets.and_then(Json::list).into_iter().flatten() {
        let words: Vec<&str> = preset.get("name").and_then(Json::text).unwrap_or("").split_whitespace().collect();
        let name: String = words.join(" ").chars().take(NAME_LENGTH).collect();
        let name = name.trim();
        let taken = result.iter().any(|p| p.name.to_lowercase() == name.to_lowercase());
        if name.is_empty() || taken || result.len() >= MOST {
            continue;
        }
        let mut look = Look::new(page);
        for key in page.preset_keys() {
            if let Some(value) = preset.get(key) {
                look.set(key, value);
            }
        }
        result.push(Preset { name: name.into(), look });
    }
    result
}

/// The presets of both pages.
pub struct Presets {
    pub sound: Vec<Preset>,
    pub effects: Vec<Preset>,
}

impl Presets {
    pub fn read(saved: &Json) -> Presets {
        Presets { sound: cleaned(saved.get("presets"), Page::Sound), effects: cleaned(saved.get("effects"), Page::Effects) }
    }

    pub fn of(&mut self, page: Page) -> &mut Vec<Preset> {
        match page {
            Page::Sound => &mut self.sound,
            Page::Effects => &mut self.effects,
        }
    }

    pub fn json(&self) -> Json {
        let list = |presets: &[Preset]| Json::List(presets.iter().map(Preset::json).collect());
        object! { "presets" => list(&self.sound), "effects" => list(&self.effects) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn clean(text: &str, page: Page) -> Vec<Preset> {
        cleaned(Json::parse(text.as_bytes()).as_ref(), page)
    }

    #[test]
    fn only_well_formed_presets_are_kept() {
        let long = "B".repeat(99);
        let kept = clean(
            &format!(
                r#"[{{"name": "  My   preset "}}, {{"name": "my PRESET"}}, {{"name": ""}}, "x", {{"mode": "pulse"}},
                    {{"name": "{long}", "mode": "nope", "brightness": 5, "delay": 400}}]"#
            ),
            Page::Sound,
        );
        assert_eq!(kept.iter().map(|p| p.name.as_str()).collect::<Vec<_>>(), ["My preset", &long[..NAME_LENGTH]]);
        assert_eq!((kept[1].look.mode, kept[1].look.brightness, kept[1].look.delay), ("fusion", 1.0, 40.0));
        assert!(kept[1].json().get("delay").is_none());
        let many: Vec<String> = (0..99).map(|n| format!(r#"{{"name": "{n}"}}"#)).collect();
        assert_eq!(clean(&format!("[{}]", many.join(",")), Page::Sound).len(), MOST);
        assert!(clean(r#"{"name": "x"}"#, Page::Sound).is_empty());
    }

    #[test]
    fn presets_of_the_effects_page() {
        let kept = clean(r#"[{"name": "Calm", "mode": "tide", "speed": 0.5}, {"name": "Odd", "mode": "fusion"}]"#, Page::Effects);
        assert_eq!(kept.iter().map(|p| (p.look.mode, p.look.speed)).collect::<Vec<_>>(), [("tide", 0.5), ("waves", 1.0)]);
        assert!(kept[0].json().get("sensitivity").is_none());
        assert_eq!(kept[0].look.painted, Look::new(Page::Effects).painted);
    }
}
