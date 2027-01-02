//! Makes a small copy of an album cover and picks its colours, with the picture reader that Windows has.
use std::ptr::{null, null_mut};

use crate::colour::{Colour, from_picture};
use crate::windows::{Com, Done, Failure, Guid, Ptr, call, create, guid, receive};

const SIZE: u32 = 160;
const SAMPLES: usize = 48; // the colours come from this many by this many places

const IMAGING: Guid = guid("cacaf262-9370-4615-a13b-9f5539da4c0a");
const FACTORY: Guid = guid("ec5ec8a9-c395-4314-9c77-54d7a935ff70");
const JPEG: Guid = guid("19e4a5aa-5662-4fc5-a0c0-1758028e1057");
const BGR: Guid = guid("6fddc324-4e03-4bfe-b185-3d77768dc90c");

#[link(name = "shlwapi")]
unsafe extern "system" {
    fn SHCreateMemStream(data: *const u8, size: u32) -> Ptr;
}

fn stream(data: &[u8]) -> Done<Com> {
    receive(|out| {
        unsafe { *out = SHCreateMemStream(if data.is_empty() { null() } else { data.as_ptr() }, data.len() as u32) };
        Ok(())
    })
}

/// Everything in a stream, unless it is larger than this.
pub fn read_all(stream: &Com, most: usize) -> Done<Vec<u8>> {
    let (mut all, mut part) = (vec![], vec![0; 65536]);
    loop {
        let mut size = 0;
        unsafe { call!(stream, 3, part.as_mut_ptr() => *mut u8, part.len() as u32 => u32, &mut size => &mut u32)? };
        if size == 0 {
            return Ok(all);
        }
        all.extend_from_slice(&part[..size as usize]);
        if all.len() > most {
            return Ok(vec![]);
        }
    }
}

/// A small JPEG of the cover and its colours.
pub fn read(data: &[u8]) -> Done<(Vec<u8>, Vec<Colour>)> {
    unsafe {
        let factory = create(&IMAGING, &FACTORY)?;
        let file = stream(data)?;
        let decoder = receive(|out| call!(factory, 4, file.pointer() => Ptr, null() => *const Guid, 0 => u32, out => *mut Ptr))?;
        let (mut kind, mut width, mut height) = (JPEG, 0, 0);
        call!(decoder, 5, &mut kind => &mut Guid)?;
        let frame = receive(|out| call!(decoder, 13, 0 => u32, out => *mut Ptr))?;
        call!(frame, 3, &mut width => &mut u32, &mut height => &mut u32)?;
        if width == 0 || height == 0 {
            return Err(Failure(-1));
        }
        let scale = (SIZE as f64 / width.max(height) as f64).min(1.0);
        let small = |side: u32| ((side as f64 * scale).round() as u32).max(1);
        let (width, height) = (small(width), small(height));

        let convert = |from: &Com| -> Done<Com> {
            let to = receive(|out| call!(factory, 10, out => *mut Ptr))?;
            call!(to, 8, from.pointer() => Ptr, &BGR => &Guid, 0 => u32, null_mut() => Ptr, 0.0 => f64, 0 => u32)?;
            Ok(to)
        };
        let shrink = |from: &Com| -> Done<Com> {
            let to = receive(|out| call!(factory, 11, out => *mut Ptr))?;
            call!(to, 8, from.pointer() => Ptr, width => u32, height => u32, 3 => u32)?;
            Ok(to)
        };
        // A JPEG can be opened smaller, at full size a big one takes a lot of memory. Others need real colours first.
        let picture = if kind == JPEG { convert(&shrink(&frame)?)? } else { shrink(&convert(&frame)?)? };
        let line = width * 3;
        let mut pixels = vec![0_u8; (line * height) as usize];
        call!(picture, 7, null() => *const i32, line => u32, pixels.len() as u32 => u32, pixels.as_mut_ptr() => *mut u8)?;

        let encoder = receive(|out| call!(factory, 8, &JPEG => &Guid, null() => *const Guid, out => *mut Ptr))?;
        let file = stream(&[])?;
        call!(encoder, 3, file.pointer() => Ptr, 2 => u32)?;
        let page = receive(|out| call!(encoder, 10, out => *mut Ptr, null_mut() => *mut Ptr))?;
        call!(page, 3, null_mut() => Ptr)?;
        call!(page, 4, width => u32, height => u32)?;
        call!(page, 6, &mut BGR.clone() => &mut Guid)?;
        call!(page, 10, height => u32, line => u32, pixels.len() as u32 => u32, pixels.as_ptr() => *const u8)?;
        call!(page, 12)?;
        call!(encoder, 11)?;
        call!(file, 5, 0 => i64, 0 => u32, null_mut() => *mut u64)?;
        Ok((read_all(&file, 1_000_000)?, from_picture(&samples(&pixels, width as usize, height as usize))))
    }
}

/// The average colour of SAMPLES by SAMPLES areas.
fn samples(pixels: &[u8], width: usize, height: usize) -> Vec<Colour> {
    let part = |i: usize, size: usize| {
        let from = i * size / SAMPLES;
        from..((i + 1) * size / SAMPLES).max(from + 1)
    };
    let mut out = Vec::with_capacity(SAMPLES * SAMPLES);
    for row in 0..SAMPLES {
        for column in 0..SAMPLES {
            let (mut sum, mut count) = ([0_u32; 3], 0);
            for y in part(row, height) {
                for x in part(column, width) {
                    let at = (y * width + x) * 3;
                    (0..3).for_each(|c| sum[c] += pixels[at + 2 - c] as u32); // stored as blue, green, red
                    count += 1;
                }
            }
            out.push(Colour(sum.map(|v| ((v + count / 2) / count) as u8)));
        }
    }
    out
}
