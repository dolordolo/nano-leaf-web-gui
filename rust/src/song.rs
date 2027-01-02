//! The song that plays now and the colours of its cover, from the same source as Windows' volume pop-up.
use std::hash::{DefaultHasher, Hash, Hasher};
use std::ptr::null_mut;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use crate::colour::Colour;
use crate::windows::{Apartment, Com, Done, Failure, Guid, Ptr, call, check, guid, maybe, receive};
use crate::{cover, lock};

const MANAGERS: Guid = guid("2050c4ee-11a0-57de-aed7-c97c70338245");
const ASYNC_INFO: Guid = guid("00000036-0000-0000-C000-000000000046");
const STREAM: Guid = guid("0000000c-0000-0000-C000-000000000046");
const LARGEST_COVER: usize = 20_000_000;

#[link(name = "runtimeobject")]
unsafe extern "system" {
    fn RoGetActivationFactory(class: Ptr, interface: &Guid, out: *mut Ptr) -> i32;
    fn WindowsCreateString(text: *const u16, size: u32, out: *mut Ptr) -> i32;
    fn WindowsDeleteString(text: Ptr) -> i32;
    fn WindowsGetStringRawBuffer(text: Ptr, size: *mut u32) -> *const u16;
}

#[link(name = "shcore")]
unsafe extern "system" {
    fn CreateStreamOverRandomAccessStream(stream: Ptr, interface: &Guid, out: *mut Ptr) -> i32;
}

#[derive(Clone, Default)]
pub struct Song {
    pub title: String,
    pub artist: String,
    pub cover: Option<Arc<Vec<u8>>>, // a small JPEG
    pub colours: Option<Vec<Colour>>, // picked from the cover
    pub version: u64,                // goes up when the song or cover changes
}

/// Keeps the song up to date for as long as the program runs, but only looks while it is wanted.
pub fn follow(song: &Mutex<Song>, wanted: impl Fn() -> bool) {
    let mut apartment = None; // until the first look, nothing of this takes memory
    let mut last = None;
    loop {
        if !wanted() {
            std::thread::sleep(Duration::from_millis(500));
            continue;
        }
        apartment.get_or_insert_with(Apartment::new);
        // If this fails, the player closed or is changing songs.
        if let Ok((title, artist, data)) = playing() {
            let mut hash = DefaultHasher::new();
            data.hash(&mut hash);
            let now = (title.clone(), artist.clone(), hash.finish());
            if last.as_ref() != Some(&now) {
                last = Some(now);
                let found = data.and_then(|data| cover::read(&data).ok());
                let (cover, colours) = found.map_or((None, None), |(jpeg, colours)| (Some(Arc::new(jpeg)), Some(colours)));
                let mut song = lock(song);
                *song = Song { title, artist, cover, colours, version: song.version + 1 };
            }
        }
        std::thread::sleep(Duration::from_millis(1500));
    }
}

/// Title, artist and cover file. Players often add the cover a moment after the title.
fn playing() -> Done<(String, String, Option<Vec<u8>>)> {
    unsafe {
        let class = Text::new("Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager")?;
        let managers = receive(|out| check(RoGetActivationFactory(class.0, &MANAGERS, out)))?;
        let manager = finished(receive(|out| call!(managers, 6, out => *mut Ptr))?)?;
        let Some(session) = maybe(|out| call!(manager, 6, out => *mut Ptr))? else {
            return Ok(Default::default());
        };
        let about = finished(receive(|out| call!(session, 7, out => *mut Ptr))?)?;
        let (mut title, mut artist) = (Text(null_mut()), Text(null_mut()));
        call!(about, 6, &mut title.0 => *mut Ptr)?;
        call!(about, 9, &mut artist.0 => *mut Ptr)?;
        let picture = maybe(|out| call!(about, 15, out => *mut Ptr))?;
        Ok((title.read(), artist.read(), picture.map(|p| download(&p)).transpose()?.flatten()))
    }
}

/// Waits for something Windows does in the background and returns what comes of it.
fn finished(work: Com) -> Done<Com> {
    unsafe {
        let (info, begin) = (work.query(&ASYNC_INFO)?, Instant::now());
        loop {
            let mut status = 0;
            call!(info, 7, &mut status => &mut i32)?;
            match status {
                0 if begin.elapsed() < Duration::from_secs(5) => std::thread::sleep(Duration::from_millis(4)),
                1 => return receive(|out| call!(work, 8, out => *mut Ptr)),
                _ => return Err(Failure(-1)),
            }
        }
    }
}

fn download(picture: &Com) -> Done<Option<Vec<u8>>> {
    unsafe {
        let opened = finished(receive(|out| call!(picture, 6, out => *mut Ptr))?)?;
        let stream = receive(|out| check(CreateStreamOverRandomAccessStream(opened.pointer(), &STREAM, out)))?;
        let data = cover::read_all(&stream, LARGEST_COVER)?;
        Ok(Some(data).filter(|d| !d.is_empty()))
    }
}

/// Text that belongs to Windows.
struct Text(Ptr);

impl Text {
    fn new(text: &str) -> Done<Text> {
        let (wide, mut out): (Vec<u16>, _) = (text.encode_utf16().collect(), null_mut());
        check(unsafe { WindowsCreateString(wide.as_ptr(), wide.len() as u32, &mut out) })?;
        Ok(Text(out))
    }

    fn read(&self) -> String {
        let mut size = 0;
        unsafe {
            let text = WindowsGetStringRawBuffer(self.0, &mut size);
            if text.is_null() { String::new() } else { String::from_utf16_lossy(std::slice::from_raw_parts(text, size as usize)) }
        }
    }
}

impl Drop for Text {
    fn drop(&mut self) {
        unsafe { WindowsDeleteString(self.0) };
    }
}
