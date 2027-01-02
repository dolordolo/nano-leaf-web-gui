//! Turns sound into things an effect can use: levels, a spectrum, drum hits, tempo and mood.
use std::collections::VecDeque;
use std::f64::consts::TAU;
use std::ops::Range;

pub const WINDOW: usize = 4096; // samples in one look at the sound
pub const HOPS_PER_SECOND: usize = 100;
pub const BANDS: usize = 36;
const DT: f64 = 1.0 / HOPS_PER_SECOND as f64;
const QUIET: f64 = 1e-3; // anything below this counts as silence

/// How much of a value survives one 10 ms step when it fades with this time constant.
fn fade(seconds: f64) -> f64 {
    (-DT / seconds).exp()
}

/// The first of the largest values.
fn peak(values: impl Iterator<Item = f64>) -> usize {
    values.enumerate().fold((0, f64::MIN), |best, (i, v)| if v > best.1 { (i, v) } else { best }).0
}

#[derive(Clone, Copy, Default)]
pub struct Hit {
    pub count: u64,
    pub level: f64, // jumps to the hit's strength, then fades
}

/// What is known about the sound at one moment.
#[derive(Clone)]
pub struct Heard {
    pub kick: Hit,
    pub snare: Hit,
    pub hat: Hit,
    pub levels: [f64; 3], // bass, mid, high
    pub spectrum: [f64; BANDS],
    pub bpm: f64,       // 0 while it isn't sure
    pub position: f64,  // whole beats plus the fraction of the current one
    pub pitch: f64,     // where most of the sound sits, 0 low to 1 high
    pub loudness: f64,  // quick overall level
    pub intensity: f64, // how busy the last few seconds were
    pub drops: u64,
}

pub const SILENCE: Heard = Heard {
    kick: Hit { count: 0, level: 0.0 },
    snare: Hit { count: 0, level: 0.0 },
    hat: Hit { count: 0, level: 0.0 },
    levels: [0.0; 3],
    spectrum: [0.0; BANDS],
    bpm: 0.0,
    position: 0.0,
    pitch: 0.0,
    loudness: 0.0,
    intensity: 0.0,
    drops: 0,
};

/// Spots sudden rises (spectral flux) that stand out from the last second of sound.
struct Onset {
    bands: Range<usize>,
    gap: f64,
    fade: f64,
    spread: f64,
    history: VecDeque<f64>,
    since: f64,
}

impl Onset {
    fn new(bands: Range<usize>, gap: f64, seconds: f64, spread: f64) -> Onset {
        Onset { bands, gap, fade: fade(seconds), spread, history: vec![0.0; HOPS_PER_SECOND].into(), since: 10.0 }
    }

    /// Returns how much stands out, for the tempo.
    fn update(&mut self, hit: &mut Hit, rise: &[f64; BANDS], awake: bool, sensitivity: f64) -> f64 {
        let flux = rise[self.bands.clone()].iter().sum::<f64>() / self.bands.len() as f64;
        let size = self.history.len() as f64;
        let mean = self.history.iter().sum::<f64>() / size;
        let spread = (self.history.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / size).sqrt();
        self.history.pop_front();
        self.history.push_back(flux);
        self.since += DT;
        hit.level *= self.fade;
        let limit = mean + self.spread * spread / sensitivity + 0.02;
        if awake && flux > limit && self.since > self.gap {
            self.since = 0.0;
            hit.count += 1;
            hit.level = (0.65 + 0.35 * (flux - limit) / (limit + 1e-6)).clamp(0.65, 1.0);
        }
        (flux - mean - spread).max(0.0)
    }
}

/// Finds the beat length by autocorrelation and keeps a clock running in step with it.
pub struct Tempo {
    flux: VecDeque<f64>,
    step: usize,
    pub period: f64, // in 10 ms steps
    rival: f64,      // another beat length and how often it was seen
    votes: u32,
    confidence: f64,
    position: f64,
}

impl Tempo {
    const LENGTH: usize = 6 * HOPS_PER_SECOND;
    const LATE: f64 = 2.0; // steps between a hit and its peak in the flux
    const LAGS: Range<usize> = 33..109; // 182 down to 55 beats a minute

    pub fn new() -> Tempo {
        let period = 0.5 * HOPS_PER_SECOND as f64;
        Tempo { flux: vec![0.0; Self::LENGTH].into(), step: 0, period, rival: period, votes: 0, confidence: 0.0, position: 0.0 }
    }

    fn bpm(&self) -> f64 {
        if self.confidence > 0.15 { 60.0 * HOPS_PER_SECOND as f64 / self.period } else { 0.0 }
    }

    pub fn update(&mut self, flux: f64) {
        self.flux.pop_front();
        self.flux.push_back(flux);
        self.position += 1.0 / self.period;
        self.step += 1;
        if self.step.is_multiple_of(40) {
            self.estimate();
        }
    }

    fn estimate(&mut self) {
        // Hits land a few steps apart, so let them overlap.
        let blur: [f64; 9] = std::array::from_fn(|i| (0.5 - 0.5 * (TAU * (i + 1) as f64 / 10.0).cos()) / 5.0);
        let smooth: Vec<f64> = (0..Self::LENGTH)
            .map(|i| blur.iter().enumerate().filter_map(|(k, b)| Some(b * self.flux.get((i + k).checked_sub(4)?)?)).sum())
            .collect();
        let mean = smooth.iter().sum::<f64>() / Self::LENGTH as f64;
        let x: Vec<f64> = smooth.iter().map(|v| v - mean).collect();
        let alike = |lag: usize| x[lag..].iter().zip(&x).map(|(a, b)| a * b).sum::<f64>();
        let whole = alike(0);
        if whole < 1e-6 {
            self.confidence *= 0.7;
            return;
        }
        let length = Self::LENGTH as f64;
        let auto: Vec<f64> = (0..4 * Self::LAGS.end + 8).map(|lag| alike(lag) / whole * length / (length - lag as f64 * 0.7)).collect();
        let score: Vec<f64> = Self::LAGS
            .map(|lag| {
                let likely = (-0.5 * ((50.0 / lag as f64).log2() / 0.8).powi(2)).exp(); // people tap near 120
                (auto[lag] + 0.5 * auto[2 * lag]) * likely
            })
            .collect();
        let top = |i: usize| i > 0 && i + 1 < score.len() && score[i] >= score[i - 1] && score[i] >= score[i + 1];
        if !(0..score.len()).any(top) {
            return;
        }
        let best = Self::LAGS.start + peak((0..score.len()).map(|i| if top(i) { score[i] } else { f64::MIN }));
        let mut period = best as f64;
        for beats in [1.0, 2.0, 4.0] {
            // each longer stretch pins the length down more precisely
            let middle = (period * beats).round_ties_even() as usize;
            let near = middle - 3 + peak(auto[middle - 3..middle + 4].iter().copied());
            let (a, b, c) = (auto[near - 1], auto[near], auto[near + 1]);
            if b > a.max(c).max(0.1) {
                period = (near as f64 + 0.5 * (a - c) / (a - 2.0 * b + c)) / beats; // read between the steps
            }
        }
        self.confidence += 0.4 * (auto[best].clamp(0.0, 1.0) - self.confidence);

        if (period / self.period - 1.0).abs() < 0.04 {
            self.period += 0.3 * (period - self.period);
            self.votes = 0;
        } else if self.votes > 0 && (period / self.rival - 1.0).abs() < 0.04 {
            self.votes += 1;
        } else {
            (self.rival, self.votes) = (period, 1);
        }
        // A surer clock takes more convincing, so a drum fill doesn't throw it off.
        if self.votes as f64 >= 2.0 + 6.0 * self.confidence {
            (self.period, self.votes) = (self.rival, 0);
        }

        // Slide the clock towards the offset where past beats line up with past hits.
        let ago = peak((0..self.period as usize).map(|offset| {
            (0..8)
                .map(|beat| {
                    let back = (offset as f64 + beat as f64 * self.period).round_ties_even() as usize;
                    (Self::LENGTH - 1).checked_sub(back).map_or(0.0, |i| smooth[i]) * 0.88_f64.powi(beat)
                })
                .sum()
        }));
        let error = ((ago as f64 + Self::LATE) / self.period - self.position).rem_euclid(1.0);
        self.position += 0.4 * if error > 0.5 { error - 1.0 } else { error };
    }
}

/// The strength of every frequency in a window, squared. A real signal fits in a transform of half the size.
struct Fourier {
    turns: Vec<[f32; 2]>, // once around the circle in WINDOW steps, the first half
    order: Vec<u16>,
    work: Vec<[f32; 2]>,
    power: Vec<f32>,
}

fn multiply(a: [f32; 2], b: [f32; 2]) -> [f32; 2] {
    [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]]
}

impl Fourier {
    const HALF: usize = WINDOW / 2;

    fn new() -> Fourier {
        let bits = Self::HALF.trailing_zeros();
        Fourier {
            turns: (0..Self::HALF)
                .map(|i| -TAU * i as f64 / WINDOW as f64)
                .map(|angle| [angle.cos() as f32, angle.sin() as f32])
                .collect(),
            order: (0..Self::HALF as u32).map(|i| (i.reverse_bits() >> (32 - bits)) as u16).collect(),
            work: vec![[0.0; 2]; Self::HALF],
            power: vec![0.0; Self::HALF + 1],
        }
    }

    fn power(&mut self, samples: &[f32], window: &[f32]) -> &[f32] {
        let half = Self::HALF;
        for (slot, from) in self.work.iter_mut().zip(&self.order) {
            let i = 2 * *from as usize;
            *slot = [samples[i] * window[i], samples[i + 1] * window[i + 1]];
        }
        let mut size = 1;
        while size < half {
            let stride = half / size;
            for block in self.work.chunks_exact_mut(2 * size) {
                let (left, right) = block.split_at_mut(size);
                for ((a, b), turn) in left.iter_mut().zip(right).zip(self.turns.iter().step_by(stride)) {
                    let t = multiply(*b, *turn);
                    *b = [a[0] - t[0], a[1] - t[1]];
                    *a = [a[0] + t[0], a[1] + t[1]];
                }
            }
            size *= 2;
        }
        // Take the two halves of the signal apart again.
        for i in 0..=half {
            let (a, b) = (self.work[i % half], self.work[(half - i) % half]);
            let even = [0.5 * (a[0] + b[0]), 0.5 * (a[1] - b[1])];
            let odd = [0.5 * (a[1] + b[1]), 0.5 * (b[0] - a[0])];
            let odd = if i < half { multiply(odd, self.turns[i]) } else { [-odd[0], -odd[1]] };
            self.power[i] = (even[0] + odd[0]).powi(2) + (even[1] + odd[1]).powi(2);
        }
        &self.power
    }
}

pub struct Analyser {
    pub heard: Heard,
    pub sensitivity: f64,
    fourier: Fourier,
    window: Vec<f32>,
    ranges: [Range<usize>; 3],
    filters: Vec<(usize, Vec<f32>)>, // for every band, where it begins and how much each frequency counts
    tilt: [f64; BANDS],
    fades: [f64; BANDS],
    peaks: [f64; 3],
    band_peaks: [f64; BANDS],
    band_means: [f64; BANDS],
    spectrum_peak: f64,
    logs: [[f64; BANDS]; 3],
    kick: Onset,
    snare: Onset,
    hat: Onset,
    tempo: Tempo,
    calm: f64, // the intensity over a longer time, to notice a drop
    since_drop: f64,
}

impl Analyser {
    pub fn new(rate: u32) -> Analyser {
        // The window leans on the newest samples, so the light doesn't trail the sound.
        let ramp = |i: usize| i as f64 / (WINDOW - 1) as f64;
        let lean: Vec<f64> = (0..WINDOW).map(|i| ramp(i).powi(6) * ((1.0 - ramp(i)) * 32.0).clamp(0.0, 1.0)).collect();
        let sum = lean.iter().sum::<f64>() / 2.0;
        let width = rate as f64 / WINDOW as f64;
        let from = |hertz: f64| ((hertz / width).ceil() as usize).min(WINDOW / 2 + 1);

        // Overlapping bands spaced the way we hear pitch, so every LED gets something to do.
        let centres: [f64; BANDS] = std::array::from_fn(|i| 38.0 * (13000.0_f64 / 38.0).powf(i as f64 / (BANDS - 1) as f64));
        let filters = centres.map(|centre| {
            let reach = (centre * 0.17).max(1.4 * width);
            let weights: Vec<f64> = (0..=WINDOW / 2).map(|i| (1.0 - (i as f64 * width - centre).abs() / reach).max(0.0)).collect();
            let (sum, first) = (weights.iter().sum::<f64>(), weights.iter().position(|w| *w > 0.0).unwrap_or(0));
            let used = weights[first..].iter().take_while(|w| **w > 0.0);
            (first, used.map(|w| (w / sum) as f32).collect())
        });
        let bands = |low: f64, high: f64| centres.partition_point(|c| *c < low)..centres.partition_point(|c| *c < high);
        Analyser {
            heard: Heard { pitch: 0.3, ..SILENCE },
            sensitivity: 1.0,
            fourier: Fourier::new(),
            window: lean.iter().map(|v| (v / sum) as f32).collect(),
            ranges: [from(30.0)..from(150.0), from(150.0)..from(2000.0), from(2000.0)..from(10000.0)],
            filters: filters.into(),
            tilt: centres.map(|c| (c / 1000.0).powf(0.6)), // treble carries less energy than bass
            fades: std::array::from_fn(|i| fade(0.16 - 0.08 * i as f64 / (BANDS - 1) as f64)),
            peaks: [QUIET; 3],
            band_peaks: [QUIET; BANDS],
            band_means: [0.0; BANDS],
            spectrum_peak: 0.25,
            logs: [[0.0; BANDS]; 3],
            kick: Onset::new(bands(35.0, 160.0), 0.22, 0.16, 1.7),
            snare: Onset::new(bands(300.0, 4000.0), 0.20, 0.14, 2.0),
            hat: Onset::new(bands(6000.0, 13500.0), 0.09, 0.07, 1.6),
            tempo: Tempo::new(),
            calm: 0.0,
            since_drop: 0.0,
        }
    }

    /// Takes in the next 10 ms. The window holds those and what came before.
    pub fn step(&mut self, samples: &[f32]) {
        let power = self.fourier.power(samples, &self.window);
        let (sensitivity, heard) = (self.sensitivity, &mut self.heard);

        // Follow the loudest recent level so quiet and loud songs both fill the range.
        let raw = self.ranges.clone().map(|r| power[r].iter().map(|v| *v as f64).sum::<f64>().sqrt());
        for (i, seconds) in [0.14, 0.18, 0.10].into_iter().enumerate() {
            self.peaks[i] = raw[i].max(self.peaks[i] * fade(6.0)).max(QUIET);
            let level = (raw[i] / self.peaks[i] * sensitivity).clamp(0.0, 1.0).powf(1.4);
            heard.levels[i] = level.max(heard.levels[i] * fade(seconds));
        }

        // Each band is judged partly against itself, so cymbals show up next to a heavy bass line.
        let bands: [f64; BANDS] = std::array::from_fn(|i| {
            let (first, weights) = &self.filters[i];
            weights.iter().zip(&power[*first..]).map(|(w, p)| (*w * *p) as f64).sum::<f64>().sqrt() * self.tilt[i]
        });
        for (top, band) in self.band_peaks.iter_mut().zip(&bands) {
            *top = band.max(*top * fade(10.0)).max(QUIET / 2.0);
        }
        let highest = self.band_peaks.iter().copied().fold(0.0, f64::max);
        let mut level: [f64; BANDS] = std::array::from_fn(|i| {
            let level = (bands[i] / (0.15 * highest + 0.85 * self.band_peaks[i])).sqrt();
            self.band_means[i] += (level - self.band_means[i]) * (1.0 - fade(1.5));
            let steady = 0.7 * self.band_means[i]; // take away the constant hum to leave the movement
            ((level - steady) / (1.0 - steady)).clamp(0.0, 1.0)
        });
        self.spectrum_peak = level.iter().copied().fold(self.spectrum_peak * fade(3.0), f64::max).max(0.25);
        level = level.map(|v| (v / self.spectrum_peak * sensitivity).clamp(0.0, 1.0));
        for i in 0..BANDS {
            heard.spectrum[i] = level[i].max(heard.spectrum[i] * self.fades[i]);
        }

        // Compare with 20 ms ago, and with neighbouring bands so vibrato isn't taken for a hit.
        let log = bands.map(|b| (1.0 + b / highest * 60.0).log10());
        let before = &self.logs[0];
        let near = |i: usize| before[i].max(before.get(i + 1).copied().unwrap_or(0.0)).max(if i > 0 { before[i - 1] } else { 0.0 });
        let rise: [f64; BANDS] = std::array::from_fn(|i| (log[i] - near(i)).max(0.0));
        self.logs = [self.logs[1], self.logs[2], log];
        let awake = raw.into_iter().fold(0.0, f64::max) > 2.0 * QUIET;
        let kick = self.kick.update(&mut heard.kick, &rise, awake && raw[0] > 0.25 * self.peaks[0], sensitivity);
        let snare = self.snare.update(&mut heard.snare, &rise, awake, sensitivity);
        self.hat.update(&mut heard.hat, &rise, awake && raw[2] > 0.2 * self.peaks[2], sensitivity);
        self.tempo.update(if awake { kick + 0.6 * snare } else { 0.0 });
        (heard.bpm, heard.position) = (self.tempo.bpm(), self.tempo.position);

        let total: f64 = heard.spectrum.iter().sum();
        if total > 0.3 {
            let pitch = heard.spectrum.iter().enumerate().map(|(i, v)| v * i as f64 / (BANDS - 1) as f64).sum::<f64>() / total;
            heard.pitch += (pitch - heard.pitch) * (1.0 - fade(0.12));
        }
        let loud = (0.55 * heard.levels[0] + 0.3 * heard.levels[1] + 0.15 * heard.levels[2]).min(1.0);
        heard.loudness = loud.max(heard.loudness * fade(0.12));
        let busy = 0.5 * raw.iter().sum::<f64>() / self.peaks.iter().sum::<f64>() + 1.6 * total / BANDS as f64;
        let busy = if awake { busy.min(1.0) } else { 0.0 };
        heard.intensity += (busy - heard.intensity) * (1.0 - fade(1.5));
        self.calm += (busy - self.calm) * (1.0 - fade(7.0));
        self.since_drop += DT;
        if heard.intensity > 1.35 * self.calm + 0.08 && self.since_drop > 8.0 {
            self.since_drop = 0.0;
            heard.drops += 1;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::demo::{RATE, beat, windows};
    use crate::rng::Rng;

    fn listen(sound: &[f32], seconds: f64) -> (Analyser, Vec<f64>) {
        let sound: Vec<f32> = std::iter::repeat_n(0.0, WINDOW).chain(sound.iter().copied()).collect();
        let (mut analyser, mut kicks) = (Analyser::new(RATE), vec![]);
        for i in 1..(seconds * 100.0) as usize {
            let before = analyser.heard.kick.count;
            windows(&sound, i as f64 / 100.0, 100.0, |w| analyser.step(w));
            if analyser.heard.kick.count != before {
                kicks.push(i as f64 / 100.0);
            }
        }
        (analyser, kicks)
    }

    #[test]
    fn kicks_and_tempo() {
        for bpm in [60.0, 90.0, 120.0, 140.0, 174.0] {
            let length = 60.0 / bpm;
            let (analyser, kicks) = listen(&beat(12.0, bpm, 1), 12.0);
            assert!((kicks.len() as f64 - 12.0 / length).abs() <= 2.0, "{bpm}: {}", kicks.len());
            assert!(kicks.iter().all(|k| ((k + length / 2.0) % length - length / 2.0).abs() < 0.05), "{bpm}");
            let found = analyser.heard.bpm; // fast music may be counted in half time
            let found = if bpm > 150.0 && found < 100.0 { found * 2.0 } else { found };
            assert!((found - bpm).abs() <= 1.0, "{bpm}: {found}");
        }
    }

    #[test]
    fn tempo_never_breaks() {
        let mut rng = Rng::new(Some(0));
        for _ in 0..60 {
            let (mut tempo, every) = (Tempo::new(), 20 + rng.below(140));
            for i in 0..900 {
                let noise = rng.unit() * [0.0, 0.3, 3.0][rng.below(3)];
                tempo.update(if i % every == 0 { 1.0 } else { 0.0 } + noise);
            }
            assert!((32.0..=109.5).contains(&tempo.period), "{}", tempo.period);
        }
    }

    #[test]
    fn quiet_music_reacts_like_loud_music() {
        for volume in [1.0, 0.03] {
            let sound: Vec<f32> = beat(8.0, 120.0, 1).iter().map(|v| v * volume).collect();
            assert!((14..=18).contains(&listen(&sound, 8.0).1.len()));
        }
    }

    #[test]
    fn silence_goes_dark() {
        let mut sound = beat(4.0, 120.0, 1);
        sound.resize(7 * RATE as usize, 0.0);
        let (analyser, kicks) = listen(&sound, 7.0);
        assert!(kicks.iter().all(|k| *k < 4.1));
        assert!(analyser.heard.levels.iter().chain(&analyser.heard.spectrum).all(|v| *v < 0.01));
    }

    #[test]
    fn steady_tone_is_not_a_beat() {
        let sound: Vec<f32> = (0..6 * RATE).map(|i| (0.3 * (TAU * 80.0 * i as f64 / RATE as f64).sin()) as f32).collect();
        assert!(listen(&sound, 6.0).1.len() <= 1); // only its start
    }
}
