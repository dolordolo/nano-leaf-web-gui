//! Draws effects to a file, so tests/test_same_as_python.py can compare them with the Python version.
//! draw <jobs.json> <sound.f32> <out.bin>
use lightshow::colour::{Colour, from_picture, gradient, swatch};
use lightshow::demo::moments_of;
use lightshow::json::Json;
use lightshow::palettes::PALETTES;
use lightshow::settings::{Look, Page};
use lightshow::stage::Stage;
use lightshow::analysis::SILENCE;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let jobs = Json::parse(&std::fs::read(&args[1]).unwrap()).unwrap();
    let sound: Vec<f32> = std::fs::read(&args[2]).unwrap().chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect();
    let number = |job: &Json, key: &str| job.get(key).and_then(Json::number).unwrap();
    let moments = moments_of(&sound, number(&jobs, "moments") as usize);
    let mut out = vec![];
    let mut floats = |values: &[f64]| values.iter().for_each(|v| out.extend(v.to_le_bytes()));
    for a in &moments {
        floats(&[a.kick.count as f64, a.snare.count as f64, a.hat.count as f64, a.kick.level, a.snare.level, a.hat.level]);
        floats(&[a.bpm, a.position, a.pitch, a.loudness, a.intensity, a.drops as f64]);
        floats(&a.levels);
        floats(&a.spectrum);
    }
    for palette in PALETTES {
        gradient(palette.colours).iter().for_each(|c| floats(c));
        swatch(palette.colours, 24).iter().for_each(|c| floats(&c.0.map(f64::from)));
    }
    let colours = |job: &Json, key: &str| -> Vec<Colour> {
        job.get(key).and_then(Json::list).into_iter().flatten().map(|c| Colour::parse(c.text().unwrap()).unwrap()).collect()
    };
    for picture in jobs.get("pictures").and_then(Json::list).unwrap() {
        let mut found = [0.0; 16];
        for (i, c) in from_picture(&colours(picture, "pixels")).iter().enumerate() {
            found[0] += 1.0;
            (0..3).for_each(|k| found[1 + 3 * i + k] = c.0[k] as f64);
        }
        floats(&found);
    }
    for job in jobs.get("jobs").and_then(Json::list).unwrap() {
        let page = if job.get("page").and_then(Json::text) == Some("sound") { Page::Sound } else { Page::Effects };
        let mut look = Look::new(page);
        for (key, value) in job.get("look").and_then(Json::object).unwrap() {
            look.set(key, value);
        }
        let (frames, dt, cover) = (number(job, "frames") as usize, number(job, "dt"), colours(job, "cover"));
        let mut stage = Stage::new(number(job, "leds") as usize, Some(number(job, "seed") as u64));
        for i in 0..frames {
            if let Some(next) = job.get("then").filter(|_| i == frames / 2) {
                next.object().unwrap().iter().for_each(|(key, value)| look.set(key, value)); // another look, half way
            }
            let a = if page == Page::Sound { &moments[i % moments.len()] } else { &SILENCE };
            let flip = job.get("flip").and_then(Json::bool) == Some(true);
            out.extend(stage.draw(a, dt, &look, Some(&cover), number(job, "quiet"), flip).as_flattened());
        }
    }
    std::fs::write(&args[3], out).unwrap();
}
