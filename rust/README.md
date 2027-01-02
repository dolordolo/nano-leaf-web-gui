# The Rust version

The same light show, panel and files as the Python version, as one program of about 1 MB. Nobody has to install Python for it.

| | Python | Rust |
| --- | --- | --- |
| Memory on the Effects page | 26 MB | 2 MB |
| Memory on the Sound page | 35 MB | 4 MB |

It uses no packages from the internet. Sound, songs, covers and the web panel go through functions that are part of Windows or written here.

## Build and use

You need [Rust](https://www.rust-lang.org/) 1.100 or newer and Microsoft's C++ build tools.

```powershell
powershell -ExecutionPolicy Bypass -File rust\build.ps1
```

That puts `lamp-control.exe` in the project folder. `Start lamp.bat` and the desktop shortcut use it if it's there. Delete it to go back to the Python version. Both read the same `lamp.json`, `settings.json` and `presets.json`, so the light stays paired.

`lamp-control.exe --help | Out-Host` lists what it can do without the panel.

## Tests

In the `rust` folder:

```powershell
cargo test --release --lib
cargo build --release --example draw
cargo build --release --features testing --target-dir target/testing
```

The last two are for these, in the project folder:

```powershell
& "$env:USERPROFILE\lamp-audio-venv\Scripts\python.exe" -m unittest tests.test_same_picture tests.test_rust_app
```

`test_same_picture` gives both versions the same sound and compares every color. `test_rust_app` runs the whole program against a simulated light.

## Where things are

The files match the Python version: `analysis.rs` hears, `effects.rs` and `scenes.rs` draw, `show.rs` plays, `lamp.rs` talks to the light and `server.rs` is the panel. `windows.rs`, `audio.rs`, `song.rs` and `cover.rs` talk to Windows. The page itself is `web/index.html`, which is built into the program.
