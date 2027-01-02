//! Random numbers. They come out the same as from numpy for the same seed, so the tests can compare
//! this program with its Python version picture by picture. (PCG64 by Melissa O'Neill, seeded like numpy.)
use std::hash::{BuildHasher, Hasher, RandomState};

const STEP: u128 = 0x2360ED051FC65DA44385DF649FCCF645;

pub struct Rng {
    state: u128,
    increment: u128,
    half: Option<u32>, // the other half of the last number
}

impl Rng {
    /// Without a seed, every run is different.
    pub fn new(seed: Option<u64>) -> Rng {
        let seed = seed.unwrap_or_else(|| RandomState::new().build_hasher().finish());
        let words = [seed as u32, (seed >> 32) as u32];
        let words = if words[1] == 0 { &words[..1] } else { &words[..] };

        let mut constant = 0x43b0d7e5_u32;
        let mut scramble = |value: u32| {
            let value = value ^ constant;
            constant = constant.wrapping_mul(0x931e8875);
            let value = value.wrapping_mul(constant);
            value ^ value >> 16
        };
        let mut pool = [0; 4];
        for (i, slot) in pool.iter_mut().enumerate() {
            *slot = scramble(words.get(i).copied().unwrap_or(0));
        }
        for from in 0..4 {
            for to in 0..4 {
                if from != to {
                    let mixed = 0xca01f9dd_u32.wrapping_mul(pool[to]).wrapping_sub(0x4973f715_u32.wrapping_mul(scramble(pool[from])));
                    pool[to] = mixed ^ mixed >> 16;
                }
            }
        }
        let mut constant = 0x8b51f9dd_u32;
        let mut words = [0_u32; 8];
        for (i, word) in words.iter_mut().enumerate() {
            let value = pool[i % 4] ^ constant;
            constant = constant.wrapping_mul(0x58f38ded);
            let value = value.wrapping_mul(constant);
            *word = value ^ value >> 16;
        }
        let long = |i: usize| (words[2 * i] as u128) | (words[2 * i + 1] as u128) << 32;
        let (start, stream) = (long(0) << 64 | long(1), long(2) << 64 | long(3));
        let mut rng = Rng { state: 0, increment: stream << 1 | 1, half: None };
        rng.step();
        rng.state = rng.state.wrapping_add(start);
        rng.step();
        rng
    }

    fn step(&mut self) {
        self.state = self.state.wrapping_mul(STEP).wrapping_add(self.increment);
    }

    fn bits(&mut self) -> u64 {
        self.step();
        ((self.state >> 64) as u64 ^ self.state as u64).rotate_right((self.state >> 122) as u32)
    }

    fn half(&mut self) -> u32 {
        self.half.take().unwrap_or_else(|| {
            let bits = self.bits();
            self.half = Some((bits >> 32) as u32);
            bits as u32
        })
    }

    /// From 0 up to, but not including, 1.
    pub fn unit(&mut self) -> f64 {
        (self.bits() >> 11) as f64 / (1_u64 << 53) as f64
    }

    /// A whole number below this one.
    pub fn below(&mut self, end: usize) -> usize {
        if end < 2 {
            return 0;
        }
        let end = end as u32;
        let uneven = end.wrapping_neg() % end; // these would make some numbers more likely
        loop {
            let product = self.half() as u64 * end as u64;
            if product as u32 >= uneven {
                return (product >> 32) as usize;
            }
        }
    }

    /// How often something happens that happens this many times on average.
    pub fn poisson(&mut self, mut mean: f64) -> usize {
        let mut count = 0;
        while mean > 0.0 {
            let part = mean.min(9.0);
            mean -= part;
            let (limit, mut product) = ((-part).exp(), self.unit());
            while product > limit {
                count += 1;
                product *= self.unit();
            }
        }
        count
    }

    /// From a normal distribution.
    pub fn normal(&mut self) -> f64 {
        (-2.0 * (1.0 - self.unit()).ln()).sqrt() * (std::f64::consts::TAU * self.unit()).cos()
    }
}

#[cfg(test)]
mod tests {
    use super::Rng;

    #[test]
    fn same_as_numpy() {
        let mut rng = Rng::new(Some(3));
        let found: Vec<f64> = (0..3).map(|_| rng.unit()).collect();
        assert_eq!(found, NUMPY_UNIT);
        assert_eq!((0..8).map(|_| rng.below(10)).collect::<Vec<_>>(), NUMPY_BELOW);
        assert_eq!((0..6).map(|_| rng.poisson(2.5)).collect::<Vec<_>>(), NUMPY_POISSON);
    }

    #[test]
    fn many_events() {
        let mut rng = Rng::new(None);
        let mean = (0..2000).map(|_| rng.poisson(40.0)).sum::<usize>() as f64 / 2000.0;
        assert!((mean - 40.0).abs() < 1.5, "{mean}");
    }

    // np.random.default_rng(3): random(), integers(10) and poisson(2.5)
    const NUMPY_UNIT: [f64; 3] = [0.08564916714362436, 0.2368105065960997, 0.8012744652063969];
    const NUMPY_BELOW: [usize; 8] = [8, 5, 0, 0, 3, 4, 6, 4];
    const NUMPY_POISSON: [usize; 6] = [2, 3, 5, 0, 3, 3];
}
