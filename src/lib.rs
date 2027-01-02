//! A music light show for Nanoleaf Matter Wi-Fi lights, driven by Windows audio.
pub mod analysis;
pub mod colour;
pub mod demo;
pub mod effects;
pub mod json;
pub mod palettes;
pub mod presets;
pub mod rng;
pub mod scenes;
pub mod settings;
pub mod stage;
pub mod audio;
pub mod cover;
pub mod lamp;
pub mod server;
pub mod show;
pub mod song;
pub mod text;
pub mod windows;

use std::sync::{Mutex, MutexGuard};

/// A thread that failed leaves nothing half done here, so what it held can still be used.
pub fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|broken| broken.into_inner())
}
