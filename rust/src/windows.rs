//! The parts of Windows this program talks to directly. All definitions come from Microsoft's own headers.
use std::ffi::c_void;
use std::fmt;
use std::ptr::{NonNull, null, null_mut};

pub type Ptr = *mut c_void;

#[repr(C)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub struct Guid(u32, u16, u16, [u8; 8]);

/// From the way they are written in the headers, with dashes.
pub const fn guid(text: &str) -> Guid {
    let (text, mut value, mut i) = (text.as_bytes(), 0_u128, 0);
    while i < text.len() {
        let digit = match text[i] {
            c @ b'0'..=b'9' => c - b'0',
            c @ b'a'..=b'f' => c - b'a' + 10,
            c @ b'A'..=b'F' => c - b'A' + 10,
            _ => 16,
        };
        if digit < 16 {
            value = value << 4 | digit as u128;
        }
        i += 1;
    }
    Guid((value >> 96) as u32, (value >> 80) as u16, (value >> 64) as u16, (value as u64).to_be_bytes())
}

#[link(name = "kernel32")]
unsafe extern "system" {
    fn AttachConsole(process: u32) -> i32;
    fn SetConsoleCtrlHandler(handler: Option<extern "system" fn(u32) -> i32>, add: i32) -> i32;
    fn CreateEventW(security: *const c_void, manual: i32, set: i32, name: *const u16) -> Ptr;
    fn WaitForSingleObject(handle: Ptr, milliseconds: u32) -> u32;
    fn CloseHandle(handle: Ptr) -> i32;
}

#[link(name = "shell32")]
unsafe extern "system" {
    fn ShellExecuteW(window: Ptr, verb: *const u16, file: *const u16, args: *const u16, folder: *const u16, show: i32) -> isize;
}

#[link(name = "ole32")]
unsafe extern "system" {
    fn CoInitializeEx(reserved: *const c_void, model: u32) -> i32;
    fn CoUninitialize();
    fn CoCreateInstance(class: &Guid, outer: Ptr, context: u32, interface: &Guid, out: *mut Ptr) -> i32;
    pub fn CoTaskMemFree(memory: Ptr);
    pub fn PropVariantClear(value: *mut c_void) -> i32;
}

/// What went wrong in Windows, by its number.
#[derive(Debug)]
pub struct Failure(pub i32);

impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "Windows error {:#010x}", self.0)
    }
}

pub type Done<T = ()> = Result<T, Failure>;

const NOTHING: Failure = Failure(0x80004003_u32 as i32); // a call that worked but handed over nothing

pub fn check(code: i32) -> Done {
    if code < 0 { Err(Failure(code)) } else { Ok(()) }
}

/// An object that belongs to Windows. Dropping it gives it back.
pub struct Com(NonNull<c_void>);

impl Com {
    pub fn pointer(&self) -> Ptr {
        self.0.as_ptr()
    }

    /// One of its functions, by its place in the header.
    ///
    /// # Safety
    /// F has to be the type of that function.
    pub unsafe fn slot<F: Copy>(&self, place: usize) -> F {
        unsafe {
            let table = *self.pointer().cast::<*const Ptr>();
            std::mem::transmute_copy(&*table.add(place))
        }
    }

    pub fn query(&self, interface: &Guid) -> Done<Com> {
        receive(|out| unsafe { call!(self, 0, interface => &Guid, out => *mut Ptr) })
    }
}

impl Drop for Com {
    fn drop(&mut self) {
        unsafe { self.slot::<unsafe extern "system" fn(Ptr) -> u32>(2)(self.pointer()) };
    }
}

/// Calls a function of an object: call!(object, its place, value => type, ...)
macro_rules! call {
    ($object:expr, $place:literal $(, $value:expr => $kind:ty)*) => {{
        let object: &$crate::windows::Com = &$object;
        let function: unsafe extern "system" fn($crate::windows::Ptr $(, $kind)*) -> i32 = object.slot($place);
        $crate::windows::check(function(object.pointer() $(, $value)*))
    }};
}
pub(crate) use call;

/// The object that a call hands over, or None if it worked but there is none.
pub fn maybe(get: impl FnOnce(*mut Ptr) -> Done) -> Done<Option<Com>> {
    let mut out = null_mut();
    get(&mut out)?;
    Ok(NonNull::new(out).map(Com))
}

pub fn receive(get: impl FnOnce(*mut Ptr) -> Done) -> Done<Com> {
    maybe(get)?.ok_or(NOTHING)
}

pub fn create(class: &Guid, interface: &Guid) -> Done<Com> {
    receive(|out| check(unsafe { CoCreateInstance(class, null_mut(), 1, interface, out) }))
}

/// Every thread that uses such objects needs one of these first.
pub struct Apartment(bool);

impl Apartment {
    pub fn new() -> Apartment {
        Apartment(unsafe { CoInitializeEx(null(), 0) } >= 0)
    }
}

impl Drop for Apartment {
    fn drop(&mut self) {
        if self.0 {
            unsafe { CoUninitialize() }
        }
    }
}

/// Something Windows signals when there is new sound.
pub struct Bell(Ptr);

impl Bell {
    pub fn new() -> Done<Bell> {
        let handle = unsafe { CreateEventW(null(), 0, 0, null()) };
        if handle.is_null() { Err(NOTHING) } else { Ok(Bell(handle)) }
    }

    pub fn handle(&self) -> Ptr {
        self.0
    }

    pub fn wait(&self, milliseconds: u32) {
        unsafe { WaitForSingleObject(self.0, milliseconds) };
    }
}

impl Drop for Bell {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0) };
    }
}

pub fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain([0]).collect()
}

/// Opens a web address in the person's browser.
pub fn open_page(address: &str) {
    let (verb, address) = (wide("open"), wide(address));
    unsafe { ShellExecuteW(null_mut(), verb.as_ptr(), address.as_ptr(), null(), null(), 1) };
}

/// Lets a command print to the window it was typed in. This program has no window of its own.
pub fn use_console(on_stop: extern "system" fn(u32) -> i32) {
    unsafe {
        AttachConsole(u32::MAX);
        SetConsoleCtrlHandler(Some(on_stop), 1);
    }
}
