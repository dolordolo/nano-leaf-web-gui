//! The colour maths behind smooth, vivid gradients.
use std::f64::consts::PI;
use std::fmt;

pub const STEPS: usize = 512;

pub type Rgb = [f64; 3]; // 0 to 1
type Matrix = [[f64; 3]; 3];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Colour(pub [u8; 3]);

pub const fn hex(value: u32) -> Colour {
    Colour([(value >> 16) as u8, (value >> 8) as u8, value as u8])
}

impl Colour {
    pub fn parse(text: &str) -> Option<Colour> {
        let digits = text.strip_prefix('#')?;
        let fine = digits.len() == 6 && digits.bytes().all(|b| b.is_ascii_hexdigit());
        fine.then(|| u32::from_str_radix(digits, 16).ok().map(hex))?
    }

    pub fn light(self) -> Rgb {
        self.0.map(|v| v as f64 / 255.0)
    }

    fn from_light(rgb: Rgb) -> Colour {
        Colour(rgb.map(|v| (v * 255.0).round_ties_even() as u8))
    }
}

impl fmt::Display for Colour {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "#{:02x}{:02x}{:02x}", self.0[0], self.0[1], self.0[2])
    }
}

// Linear sRGB to OKLab and back, by Björn Ottosson (public domain).
const TO_LMS: Matrix = [
    [0.4122214708, 0.5363325363, 0.0514459929],
    [0.2119034982, 0.6806995451, 0.1073969566],
    [0.0883024619, 0.2817188376, 0.6299787005],
];
const TO_LAB: Matrix = [
    [0.2104542553, 0.7936177850, -0.0040720468],
    [1.9779984951, -2.4285922050, 0.4505937099],
    [0.0259040371, 0.7827717662, -0.8086757660],
];
const FROM_LAB: Matrix = inverse(TO_LAB);
const FROM_LMS: Matrix = inverse(TO_LMS);

const fn cross(a: Rgb, b: Rgb) -> Rgb {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

const fn inverse(m: Matrix) -> Matrix {
    let sides = [cross(m[1], m[2]), cross(m[2], m[0]), cross(m[0], m[1])];
    let size = m[0][0] * sides[0][0] + m[0][1] * sides[0][1] + m[0][2] * sides[0][2];
    let mut out = [[0.0; 3]; 3];
    let mut i = 0;
    while i < 9 {
        out[i / 3][i % 3] = sides[i % 3][i / 3] / size;
        i += 1;
    }
    out
}

fn times(m: &Matrix, v: Rgb) -> Rgb {
    [0, 1, 2].map(|i| m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2])
}

fn to_oklab(rgb: Rgb) -> Rgb {
    let linear = rgb.map(|v| if v <= 0.04045 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) });
    times(&TO_LAB, times(&TO_LMS, linear).map(f64::cbrt))
}

fn from_oklab(lab: Rgb) -> Rgb {
    let linear = times(&FROM_LMS, times(&FROM_LAB, lab).map(|v| v * v * v));
    linear.map(|v| v.clamp(0.0, 1.0)).map(|v| if v <= 0.0031308 { v * 12.92 } else { 1.055 * v.powf(1.0 / 2.4) - 0.055 })
}

fn high(v: Rgb) -> f64 {
    v[0].max(v[1]).max(v[2])
}

fn low(v: Rgb) -> f64 {
    v[0].min(v[1]).min(v[2])
}

pub fn map2(a: Rgb, b: Rgb, f: impl Fn(f64, f64) -> f64) -> Rgb {
    [f(a[0], b[0]), f(a[1], b[1]), f(a[2], b[2])]
}

/// STEPS colours that run through the palette and loop back to its start.
///
/// Mixing in OKLab keeps the hues between two colours natural. It also greys them a little, which
/// looks washed out on LEDs, so most of the saturation is put back. Opposite colours still pass
/// through a pale mix, because forcing a hue there would jump through unrelated colours.
pub fn gradient(colours: &[Colour]) -> Vec<Rgb> {
    let stops: Vec<(Rgb, f64, f64)> = colours
        .iter()
        .map(|c| {
            let rgb = c.light();
            (to_oklab(rgb), high(rgb), (high(rgb) - low(rgb)) / high(rgb).max(1e-6))
        })
        .collect();
    (0..STEPS)
        .map(|step| {
            let at = (step * stops.len()) as f64 / STEPS as f64;
            let (from, part) = (at as usize, at % 1.0);
            let (a, b) = (stops[from], stops[(from + 1) % stops.len()]);
            let mix = |a: f64, b: f64| a + (b - a) * part;
            let rgb = from_oklab(map2(a.0, b.0, mix));
            let (high, low, value) = (high(rgb), low(rgb), mix(a.1, b.1));
            let saturation = mix(a.2, b.2).min(1.8 * (high - low) / high.max(1e-6));
            rgb.map(|v| {
                let hue = (v - low) / (high - low).max(1e-3); // 0 to 1 across the three channels
                (value * (1.0 - saturation * (1.0 - hue))).clamp(0.0, 1.0)
            })
        })
        .collect()
}

/// A few colours along the palette, from its first to its last, for showing it on screen.
pub fn swatch(colours: &[Colour], steps: usize) -> Vec<Colour> {
    if colours.len() == 1 {
        return colours.to_vec();
    }
    let (table, end) = (gradient(colours), (colours.len() - 1) as f64 / colours.len() as f64 * STEPS as f64);
    (0..steps).map(|i| Colour::from_light(table[(i as f64 * (end / (steps - 1) as f64)) as usize])).collect()
}

/// Hands out palette colours. New palettes fade in instead of jumping.
pub struct Ink {
    colours: Vec<Colour>,
    target: Vec<Rgb>,
    table: Vec<Rgb>, // the same as target, unless a new palette is fading in
    fading: bool,
    pub phase: f64,
    pub spread: f64,
    pub count: usize,         // how many colours the palette has
    pub painted: Vec<Colour>, // the colours of the lamp the person painted, bottom to top
}

impl Ink {
    pub fn new(phase: f64) -> Ink {
        Ink { colours: vec![], target: vec![], table: vec![], fading: false, phase, spread: 0.35, count: 1, painted: vec![] }
    }

    pub fn set(&mut self, colours: &[Colour], dt: f64) {
        if self.colours != colours {
            self.colours = colours.to_vec();
            self.target = gradient(colours);
            self.count = colours.len();
            self.fading = !self.table.is_empty();
            if !self.fading {
                self.table = self.target.clone();
            }
        }
        if self.fading {
            let (step, mut left) = (1.0 - (-dt / 0.25).exp(), 0.0_f64);
            for (now, end) in self.table.iter_mut().zip(&self.target) {
                *now = map2(*now, *end, |a, b| a + (b - a) * step);
                left = left.max(high(map2(*now, *end, |a, b| (a - b).abs())));
            }
            if left < 0.004 {
                self.table.clone_from(&self.target);
                self.fading = false;
            }
        }
    }

    /// The colour at a position along the palette, where one whole loop is 1.
    pub fn paint(&self, position: f64) -> Rgb {
        self.table[((self.phase + position).rem_euclid(1.0) * STEPS as f64) as usize % STEPS]
    }
}

/// The most striking colours of some pixels, by weighted k-means.
pub fn from_picture(pixels: &[Colour]) -> Vec<Colour> {
    const COUNT: usize = 5;
    let lab: Vec<Rgb> = pixels.iter().map(|p| to_oklab(p.light())).collect();
    let chroma: Vec<f64> = lab.iter().map(|c| c[1].hypot(c[2])).collect();
    let weight: Vec<f64> = lab.iter().zip(&chroma).map(|(c, v)| v.powf(1.5) * (c[0] * 2.0).clamp(0.0, 1.0) + 1e-5).collect();
    let mut sorted = chroma;
    sorted.sort_by(f64::total_cmp);
    if sorted[(0.97 * (sorted.len() - 1) as f64) as usize] < 0.035 {
        return vec![hex(0xffb46b), hex(0xfff4ea), hex(0x7fa8ff)]; // a black and white cover
    }
    let far = |a: &Rgb, b: &Rgb| (0..3).map(|i| (a[i] - b[i]).powi(2)).sum::<f64>();
    let first_max = |values: &mut dyn Iterator<Item = f64>| {
        values.enumerate().fold((0, f64::MIN), |best, (i, v)| if v > best.1 { (i, v) } else { best }).0
    };
    let mut centres = vec![lab[first_max(&mut weight.iter().copied())]];
    while centres.len() < COUNT {
        // start from colours that are far apart
        let distance = |c: &Rgb| centres.iter().map(|m| far(c, m)).fold(f64::MAX, f64::min);
        let next = first_max(&mut lab.iter().zip(&weight).map(|(c, w)| distance(c) * w));
        centres.push(lab[next]);
    }
    let mut share = [0.0; COUNT];
    for _ in 0..12 {
        let mut sums = [[0.0; 3]; COUNT];
        share = [0.0; COUNT];
        for (c, w) in lab.iter().zip(&weight) {
            let near = first_max(&mut centres.iter().map(|m| -far(c, m)));
            share[near] += w;
            for i in 0..3 {
                sums[near][i] += c[i] * w;
            }
        }
        for i in 0..COUNT {
            if share[i] > 0.0 {
                centres[i] = sums[i].map(|v| v / share[i]);
            }
        }
    }
    let total: f64 = share.iter().sum();
    let mut kept: Vec<Rgb> = centres.iter().zip(share).filter(|(_, s)| *s > 0.03 * total).map(|(c, _)| *c).collect();
    let angle = |c: &Rgb| c[2].atan2(c[1]).clamp(-PI, PI);
    kept.sort_by(|a, b| angle(a).total_cmp(&angle(b))); // neighbours blend well
    kept.iter()
        .map(|c| {
            let rgb = from_oklab(*c);
            let (high, low) = (high(rgb), low(rgb));
            let saturation = ((high - low) / high.max(1e-3) * 1.5).clamp(0.0, 1.0); // LEDs wash colours out
            Colour::from_light(rgb.map(|v| 1.0 - saturation * (1.0 - (v - low) / (high - low).max(1e-3))))
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::palettes::PALETTES;
    use crate::rng::Rng;

    #[test]
    fn gradients_hit_their_colours_and_stay_vivid() {
        for palette in PALETTES {
            let table = gradient(palette.colours);
            let darkest = palette.colours.iter().map(|c| high(c.light())).fold(1.0, f64::min);
            assert!(table.iter().all(|c| high(*c) > darkest - 0.02), "{}", palette.key);
            for (i, stop) in palette.colours.iter().enumerate() {
                let at = (i as f64 * STEPS as f64 / palette.colours.len() as f64).round_ties_even() as usize;
                assert!(high(map2(table[at], stop.light(), |a, b| (a - b).abs())) < 0.05, "{}", palette.key);
            }
        }
    }

    #[test]
    fn picture_colours() {
        let mut rng = Rng::new(Some(0));
        let mut cover = Vec::new();
        for (count, rgb) in [(1500, [0.1, 0.1, 0.1]), (500, [0.8, 0.1, 0.1]), (300, [0.1, 0.2, 0.8])] {
            cover.extend((0..count).map(|_| Colour(rgb.map(|v| ((v + 0.01 * rng.normal()).clamp(0.0, 1.0) * 255.0) as u8))));
        }
        let found = from_picture(&cover);
        assert!(found.iter().any(|c| c.0[0] > 230 && c.0[2] < 76), "red");
        assert!(found.iter().any(|c| c.0[2] > 230 && c.0[0] < 76), "blue");
        assert_eq!(from_picture(&[Colour([128; 3]); 100]).len(), 3); // a grey cover
        assert!(!from_picture(&[hex(0xff0000)]).is_empty());
    }

    #[test]
    fn only_real_colours() {
        assert_eq!(Colour::parse("#FF8000"), Some(hex(0xff8000)));
        assert_eq!(hex(0x0a0b0c).to_string(), "#0a0b0c");
        for wrong in ["", "#", "ff8000", "#ff800", "#ff80000", "#ff80zz", "#+f8000", "#ffé00"] {
            assert_eq!(Colour::parse(wrong), None, "{wrong}");
        }
    }
}
