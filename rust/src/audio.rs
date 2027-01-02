//! Records what Windows is playing, straight from the default output (WASAPI loopback).
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crate::analysis::{HOPS_PER_SECOND, WINDOW};
use crate::lock;

const SILENCE: f32 = 1e-4; // quieter than this is nothing: paused programs can send noise around 3e-5
const MAX_HOPS: usize = 10; // after a hiccup, skip old sound instead of catching up

struct Sound {
    newest: Vec<f32>,
    total: usize,
    heard: Option<Instant>,
}

/// Where the recording thread leaves the sound.
#[derive(Clone)]
struct Shelf(Arc<Mutex<Sound>>, Arc<AtomicBool>);

impl Shelf {
    fn stopped(&self) -> bool {
        self.1.load(Ordering::Relaxed)
    }

    /// Takes sound with any number of channels and keeps their average.
    fn add(&self, samples: &[f32], channels: usize) {
        let mut sound = lock(&self.0);
        let size = sound.newest.len();
        let count = samples.len() / channels;
        let frames = samples.chunks_exact(channels).skip(count.saturating_sub(size));
        let kept = count.min(size);
        sound.newest.copy_within(kept.., 0);
        let mut loudest = 0.0_f32;
        for (slot, frame) in sound.newest[size - kept..].iter_mut().zip(frames) {
            *slot = frame.iter().sum::<f32>() / channels as f32;
            loudest = loudest.max(slot.abs());
        }
        sound.total += count;
        if loudest > SILENCE {
            sound.heard = Some(Instant::now());
        }
    }
}

pub struct Recorder {
    pub name: String,
    pub rate: u32,
    shelf: Shelf,
    thread: Option<JoinHandle<()>>,
    used: usize,
    silent_since: Option<Instant>,
    look: Vec<f32>,
}

impl Recorder {
    /// Listens to the current default output. None if there is none.
    pub fn open() -> Option<Recorder> {
        Recorder::start(None)
    }

    fn start(heard: Option<Instant>) -> Option<Recorder> {
        let shelf = Shelf(Arc::new(Mutex::new(Sound { newest: vec![], total: 0, heard })), Arc::default());
        let (ready, answer) = mpsc::channel();
        let theirs = shelf.clone();
        let begin = move |name: String, rate: u32| {
            lock(&theirs.0).newest = vec![0.0; WINDOW + (MAX_HOPS + 1) * rate as usize / HOPS_PER_SECOND];
            let _ = ready.send((name, rate));
            theirs.clone()
        };
        let thread = thread::Builder::new().name("sound".into()).spawn(move || source::record(begin)).ok()?;
        let (name, rate) = answer.recv().ok()?; // the sender is gone if it didn't work
        Some(Recorder { name, rate, shelf, thread: Some(thread), used: 0, silent_since: None, look: vec![] })
    }

    /// Connects again, maybe to another output by now. Returns whether it is another one, or None if there is none.
    pub fn again(&mut self) -> Option<bool> {
        self.close();
        let next = Recorder::start(lock(&self.shelf.0).heard)?;
        let changed = (&next.name, next.rate) != (&self.name, self.rate);
        *self = next;
        Some(changed)
    }

    fn close(&mut self) {
        self.shelf.1.store(true, Ordering::Relaxed);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }

    /// For how many seconds nothing has played.
    pub fn quiet_for(&self) -> f64 {
        lock(&self.shelf.0).heard.map_or(f64::MAX, |at| at.elapsed().as_secs_f64())
    }

    /// One window of recent sound for every 10 ms that passed since the last call.
    pub fn windows(&mut self, now: Instant, mut each: impl FnMut(&[f32])) {
        if self.quiet_for() > 0.15 {
            // Windows sends nothing during silence, so stand in for it to let the lights fade.
            let since = self.silent_since.get_or_insert(now);
            let hops = (now.saturating_duration_since(*since).as_secs_f64() * HOPS_PER_SECOND as f64) as usize;
            *since += Duration::from_secs(1) / HOPS_PER_SECOND as u32 * hops as u32;
            self.used = lock(&self.shelf.0).total;
            let nothing = [0.0; WINDOW];
            (0..hops.min(MAX_HOPS)).for_each(|_| each(&nothing));
            return;
        }
        self.silent_since = None;
        let hop = self.rate as usize / HOPS_PER_SECOND;
        let total = {
            let sound = lock(&self.shelf.0);
            self.look.clone_from(&sound.newest);
            sound.total
        };
        let hops = (total - self.used) / hop;
        self.used += hops * hop;
        let end = self.look.len() - (total - self.used);
        for i in (0..hops.min(MAX_HOPS)).rev() {
            each(&self.look[end - i * hop - WINDOW..end - i * hop]);
        }
    }
}

impl Drop for Recorder {
    fn drop(&mut self) {
        self.close();
    }
}

#[cfg(not(feature = "testing"))]
mod source {
    use super::Shelf;
    use crate::windows::{Apartment, Bell, Com, CoTaskMemFree, Done, Failure, Guid, PropVariantClear, Ptr, call, create, guid, receive};
    use std::ptr::{null, null_mut};

    const ENUMERATOR: Guid = guid("BCDE0395-E52F-467C-8E3D-C4579291692E");
    const DEVICES: Guid = guid("A95664D2-9614-4F35-A746-DE8DB63617E6");
    const CLIENT: Guid = guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
    const CAPTURE: Guid = guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317");
    const FLOAT: Guid = guid("00000003-0000-0010-8000-00aa00389b71");
    const NAME: (Guid, u32) = (guid("a45c254e-df1c-4efd-8020-67d146a850e0"), 14);
    const LOOPBACK_WITH_BELL: u32 = 0x0002_0000 | 0x0004_0000;
    const SILENT: u32 = 2;
    const BUFFER: i64 = 2_000_000; // 200 ms in steps of 100 ns. It only matters after a hiccup

    #[repr(C)]
    struct Key(Guid, u32);

    /// Runs until the recorder is dropped or the output goes away.
    pub(super) fn record(begin: impl FnOnce(String, u32) -> Shelf) {
        let _apartment = Apartment::new();
        let _ = capture(begin);
    }

    fn capture(begin: impl FnOnce(String, u32) -> Shelf) -> Done {
        unsafe {
            let devices = create(&ENUMERATOR, &DEVICES)?;
            let device = receive(|out| call!(devices, 4, 0 => u32, 0 => u32, out => *mut Ptr))?; // where programs play now
            let client = receive(|out| call!(device, 3, &CLIENT => &Guid, 1 => u32, null_mut() => Ptr, out => *mut Ptr))?;
            let mut format: *mut u8 = null_mut();
            call!(client, 8, &mut format => &mut *mut u8)?;
            let (channels, rate) = (format.add(2).cast::<u16>().read_unaligned() as usize, format.add(4).cast::<u32>().read_unaligned());
            let kind = format.cast::<u16>().read_unaligned();
            let float = kind == 3 || kind == 0xfffe && format.add(24).cast::<Guid>().read_unaligned() == FLOAT;
            let bell = Bell::new()?;
            let started = if float && channels > 0 && rate >= 8000 {
                call!(client, 3, 0 => u32, LOOPBACK_WITH_BELL => u32, BUFFER => i64, 0 => i64, format => *const u8, null() => *const Guid)
            } else {
                Err(Failure(0x8889_0008_u32 as i32)) // Windows mixes sound as floats, so this doesn't happen
            };
            CoTaskMemFree(format.cast());
            started?;
            call!(client, 13, bell.handle() => Ptr)?;
            let capture = receive(|out| call!(client, 14, &CAPTURE => &Guid, out => *mut Ptr))?;
            call!(client, 10)?;
            let shelf = begin(name(&device).unwrap_or_else(|_| "Windows sound output".into()), rate);
            let mut nothing = vec![];
            while !shelf.stopped() {
                bell.wait(100);
                loop {
                    let (mut data, mut frames, mut flags) = (null_mut::<f32>(), 0_u32, 0_u32);
                    call!(capture, 5, &mut frames => &mut u32)?;
                    if frames == 0 {
                        break;
                    }
                    call!(capture, 3, &mut data => &mut *mut f32, &mut frames => &mut u32, &mut flags => &mut u32,
                          null_mut() => *mut u64, null_mut() => *mut u64)?;
                    let size = frames as usize * channels;
                    if flags & SILENT != 0 || data.is_null() {
                        nothing.resize(size, 0.0);
                        shelf.add(&nothing, channels);
                    } else {
                        shelf.add(std::slice::from_raw_parts(data, size), channels);
                    }
                    call!(capture, 4, frames => u32)?;
                }
            }
            call!(client, 11)
        }
    }

    fn name(device: &Com) -> Done<String> {
        unsafe {
            let store = receive(|out| call!(device, 4, 0 => u32, out => *mut Ptr))?;
            let mut value = [0_u64; 3]; // a PROPVARIANT: the kind of value, then the value
            call!(store, 5, &Key(NAME.0, NAME.1) => &Key, value.as_mut_ptr() => *mut u64)?;
            let text = value[1] as *const u16;
            let result = if value[0] as u16 == 31 && !text.is_null() {
                let size = (0..).take_while(|i| *text.add(*i) != 0).count();
                Ok(String::from_utf16_lossy(std::slice::from_raw_parts(text, size)))
            } else {
                Err(Failure(-1))
            };
            PropVariantClear(value.as_mut_ptr().cast());
            result
        }
    }
}

/// For the tests: a kick drum exactly once a second on the PC's clock, so the light's timing can be measured.
#[cfg(feature = "testing")]
pub mod source {
    use super::Shelf;
    use std::f64::consts::TAU;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::time::Duration;

    pub const NONE: usize = 0;
    pub const DRUM: usize = 1;
    pub static PLAYS: AtomicUsize = AtomicUsize::new(DRUM); // or 2, the noise of a paused program
    pub static OPENED: AtomicUsize = AtomicUsize::new(0);
    pub static OPEN: AtomicUsize = AtomicUsize::new(0);

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn QueryPerformanceCounter(count: &mut i64) -> i32;
        fn QueryPerformanceFrequency(count: &mut i64) -> i32;
    }

    fn clock() -> f64 {
        let (mut count, mut each) = (0, 1);
        unsafe {
            QueryPerformanceCounter(&mut count);
            QueryPerformanceFrequency(&mut each);
        }
        count as f64 / each as f64
    }

    pub(super) fn record(begin: impl FnOnce(String, u32) -> Shelf) {
        OPENED.fetch_add(1, Ordering::Relaxed);
        if PLAYS.load(Ordering::Relaxed) == NONE {
            return;
        }
        OPEN.fetch_add(1, Ordering::Relaxed);
        let (shelf, start, mut made) = (begin("Test drum".into(), 48000), clock(), 0);
        while !shelf.stopped() {
            std::thread::sleep(Duration::from_millis(5));
            let ready = ((clock() - start) * 48000.0) as usize / 480 * 480;
            let sound: Vec<f32> = (made..ready)
                .map(|i| (start + i as f64 / 48000.0) % 1.0)
                .map(|t| if PLAYS.load(Ordering::Relaxed) == DRUM { 0.6 * (TAU * 60.0 * t).sin() * (-t / 0.06).exp() } else { 3e-5 } as f32)
                .collect();
            shelf.add(&sound, 1);
            made = ready;
        }
        OPEN.fetch_sub(1, Ordering::Relaxed);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn recorder(size: usize) -> Recorder {
        let sound = Sound { newest: vec![0.0; size], total: 0, heard: None };
        let shelf = Shelf(Arc::new(Mutex::new(sound)), Arc::default());
        Recorder { name: "".into(), rate: 48000, shelf, thread: None, used: 0, silent_since: None, look: vec![] }
    }

    #[test]
    fn windows_follow_each_other() {
        let (mut recorder, mut ends, mut sent) = (recorder(WINDOW + 11 * 480), vec![], 1);
        for size in [480, 700, 260, 1500, 480, 1000] {
            let sound: Vec<f32> = (sent..sent + size).flat_map(|v| [v as f32 - 1.0, v as f32 + 1.0]).collect();
            recorder.shelf.add(&sound, 2);
            sent += size;
            recorder.windows(Instant::now(), |w| ends.push(w[WINDOW - 1] as usize));
        }
        assert_eq!(ends, (480..sent).step_by(480).collect::<Vec<_>>());
    }

    #[test]
    fn a_hiccup_skips_old_sound() {
        let mut recorder = recorder(WINDOW + 11 * 480);
        recorder.shelf.add(&vec![0.5; 480 * 40 + 479], 1);
        let mut count = 0;
        recorder.windows(Instant::now(), |_| count += 1);
        assert_eq!(count, MAX_HOPS);
        recorder.windows(Instant::now(), |_| count += 1);
        assert_eq!(count, MAX_HOPS);
    }

    #[test]
    fn silence_is_filled_in() {
        let (mut recorder, start, mut count) = (recorder(WINDOW + 11 * 480), Instant::now(), 0);
        for ms in (0..=200).step_by(20) {
            recorder.windows(start + Duration::from_millis(ms), |w| count += w.iter().all(|v| *v == 0.0) as usize);
        }
        assert!((19..=20).contains(&count), "{count}");
    }
}
