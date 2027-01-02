//! Talks to the lamp: pairing, settings over HTTP and live frames over UDP.
use std::fmt;
use std::io::{self, Read, Write};
use std::net::{TcpStream, ToSocketAddrs, UdpSocket};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use crate::json::Json;
use crate::object;
use crate::text::{HIDDEN, hide, is_private_label};

const HTTP_PORT: u16 = 16021;
const UDP_PORT: u16 = 60222;
const LEDS_PER_PACKET: usize = 150; // keeps each packet below the usual 1500 byte network limit
const MOST_LEDS: f64 = 5000.0;
const MOST_BYTES: usize = 1_000_000; // in an answer
const PATIENCE: Duration = Duration::from_secs(3);
pub const WARM_WHITE: [u8; 3] = [255, 150, 70];

/// What can go wrong.
#[derive(Debug)]
pub enum Trouble {
    Fixable(String),    // something the person can fix, with a message they can act on
    Refused(u16),       // the lamp answered with this HTTP status
    Unreadable(String), // it answered with something that isn't JSON
    Network(String),
}

impl fmt::Display for Trouble {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            Trouble::Fixable(text) | Trouble::Network(text) => f.write_str(text),
            Trouble::Refused(status) => write!(f, "the lamp answered with HTTP {status}"),
            Trouble::Unreadable(_) => f.write_str("the lamp's answer makes no sense"),
        }
    }
}

impl From<io::Error> for Trouble {
    fn from(error: io::Error) -> Trouble {
        Trouble::Network(format!("no connection to the lamp ({})", error.kind()))
    }
}

impl From<io::ErrorKind> for Trouble {
    fn from(kind: io::ErrorKind) -> Trouble {
        io::Error::from(kind).into()
    }
}

pub type Answer<T> = Result<T, Trouble>;

fn connect_to(ip: &str, patience: Duration) -> io::Result<TcpStream> {
    let address = (ip, HTTP_PORT).to_socket_addrs()?.next().ok_or(io::ErrorKind::AddrNotAvailable)?;
    TcpStream::connect_timeout(&address, patience)
}

fn request(ip: &str, method: &str, path: &str, body: Option<&Json>) -> Answer<Json> {
    if !path.bytes().chain(ip.bytes()).all(|b| b.is_ascii_graphic()) {
        return Err(Trouble::Network("the saved address or access key is damaged".into()));
    }
    let mut lamp = connect_to(ip, PATIENCE)?;
    lamp.set_read_timeout(Some(PATIENCE))?;
    lamp.set_write_timeout(Some(PATIENCE))?;
    let mut text = format!("{method} /api/v1/{path} HTTP/1.1\r\nHost: {ip}:{HTTP_PORT}\r\nAccept-Encoding: identity\r\n");
    if let Some(body) = body {
        let body = body.to_string();
        text += &format!("Content-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}", body.len());
    } else {
        text += "\r\n";
    }
    lamp.write_all(text.as_bytes())?;

    let mut reader = Incoming { from: lamp, data: vec![], end: Instant::now() + 3 * PATIENCE };
    let (status, size, chunked) = loop {
        let head = reader.until(b"\r\n\r\n")?;
        let head = String::from_utf8_lossy(&head).into_owned();
        let status: u16 = head.split(' ').nth(1).and_then(|s| s.get(..3)).and_then(|s| s.parse().ok()).ok_or(io::ErrorKind::InvalidData)?;
        let field = |name: &str| {
            let mut fields = head.lines().skip(1).filter_map(|line| line.split_once(':'));
            fields.find(|(key, _)| key.trim().eq_ignore_ascii_case(name)).map(|(_, value)| value.trim().to_string())
        };
        if status >= 200 {
            let chunked = field("Transfer-Encoding").is_some_and(|v| v.to_lowercase().contains("chunked"));
            break (status, field("Content-Length").and_then(|v| v.parse::<usize>().ok()), chunked);
        }
    };
    if status >= 300 {
        return Err(Trouble::Refused(status));
    }
    let body = match size {
        _ if chunked => {
            let mut all = vec![];
            loop {
                let line = String::from_utf8_lossy(&reader.until(b"\r\n")?).into_owned();
                let size = usize::from_str_radix(line.split(';').next().unwrap_or("").trim(), 16).map_err(|_| io::ErrorKind::InvalidData)?;
                if size == 0 {
                    break all;
                }
                all.extend(reader.exactly(size)?);
                reader.exactly(2)?;
            }
        }
        Some(size) => reader.exactly(size)?, // some firmware sends one even with 204, which means no content
        None if status == 204 => vec![],
        None => reader.rest()?,
    };
    if body.trim_ascii().is_empty() {
        return Ok(Json::Null);
    }
    Json::parse(&body).ok_or_else(|| Trouble::Unreadable(String::from_utf8_lossy(&body).into_owned()))
}

/// What the lamp sends. It may not take forever or fill the memory.
struct Incoming {
    from: TcpStream,
    data: Vec<u8>,
    end: Instant,
}

impl Incoming {
    fn more(&mut self) -> io::Result<bool> {
        if self.data.len() > MOST_BYTES || Instant::now() > self.end {
            return Err(io::ErrorKind::TimedOut.into());
        }
        let mut part = [0; 4096];
        let size = self.from.read(&mut part)?;
        self.data.extend_from_slice(&part[..size]);
        Ok(size > 0)
    }

    fn until(&mut self, mark: &[u8]) -> io::Result<Vec<u8>> {
        loop {
            if let Some(at) = self.data.windows(mark.len()).position(|w| w == mark) {
                let mut found: Vec<u8> = self.data.drain(..at + mark.len()).collect();
                found.truncate(at);
                return Ok(found);
            }
            if !self.more()? {
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
        }
    }

    fn exactly(&mut self, size: usize) -> io::Result<Vec<u8>> {
        while self.data.len() < size {
            if !self.more()? {
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
        }
        Ok(self.data.drain(..size).collect())
    }

    fn rest(&mut self) -> io::Result<Vec<u8>> {
        while self.more()? {}
        Ok(std::mem::take(&mut self.data))
    }
}

/// The scene in an answer, or "" if it holds no name.
///
/// Firmware 5.2 wraps the plain text that older firmware sends in an object: {"select": "Cozy Glow"}.
pub fn scene_name(answer: Option<&Json>) -> String {
    let inner = |answer: &Json| match answer {
        Json::Object(_) => answer.get("select").or(answer.get("animName")).cloned(),
        other => Some(other.clone()),
    };
    answer.and_then(inner).as_ref().and_then(Json::text).unwrap_or("").into()
}

/// Stream control packets with no fade time.
pub fn packets(leds: &[[u8; 3]]) -> impl Iterator<Item = Vec<u8>> {
    leds.chunks(LEDS_PER_PACKET).enumerate().map(|(i, part)| {
        let mut packet = (part.len() as u16).to_be_bytes().to_vec();
        for (k, [red, green, blue]) in part.iter().enumerate() {
            let [high, low] = ((i * LEDS_PER_PACKET + k) as u16).to_be_bytes();
            packet.extend([high, low, *red, *green, *blue, 0, 0, 0]); // no extra white, no fade
        }
        packet
    })
}

pub struct Lamp {
    pub ip: String,
    token: String,
    udp: UdpSocket,
}

impl Lamp {
    pub fn new(ip: &str, token: &str) -> Answer<Lamp> {
        Ok(Lamp { ip: ip.into(), token: token.into(), udp: UdpSocket::bind("0.0.0.0:0")? })
    }

    fn call(&self, method: &str, path: &str, body: Option<Json>) -> Answer<Json> {
        request(&self.ip, method, &format!("{}/{path}", self.token), body.as_ref())
    }

    /// What the lamp answers, or None if its firmware has nothing readable there.
    fn ask(&self, path: &str) -> Answer<Option<Json>> {
        match self.call("GET", path, None) {
            Ok(answer) => Ok(Some(answer)),
            Err(Trouble::Unreadable(_) | Trouble::Refused(404)) => Ok(None),
            Err(other) => Err(other),
        }
    }

    pub fn info(&self) -> Answer<Json> {
        self.call("GET", "", None)
    }

    pub fn led_count(&self) -> Answer<usize> {
        let answer = self.ask("length")?;
        let count = answer.as_ref().and_then(|a| if a.object().is_some() { a.get("numLEDs") } else { Some(a) }).and_then(Json::number);
        match count {
            Some(count) if count.fract() == 0.0 && (1.0..=MOST_LEDS).contains(&count) => Ok(count as usize),
            _ => Err(Trouble::Fixable(
                "The lamp didn't say how many LEDs it has. Update its firmware in the Nanoleaf app, then press Start again.".into(),
            )),
        }
    }

    /// Name of the current scene, or "" if the lamp names none.
    ///
    /// While a program controls the lamp live, the name starts with * or is empty, depending on the firmware.
    pub fn scene(&self) -> Answer<String> {
        Ok(scene_name(self.ask("effects/select")?.as_ref()))
    }

    /// None if the lamp doesn't say. The button on its cable counts too.
    pub fn is_on(&self) -> Answer<Option<bool>> {
        let mut answer = self.ask("state/on")?;
        while let Some(Json::Object(_)) = &answer {
            // {"on": {"value": true}}, or only the inner part
            answer = answer.as_ref().and_then(|a| a.get("on").or(a.get("value"))).cloned();
        }
        Ok(answer.as_ref().and_then(Json::bool))
    }

    pub fn power(&self, on: bool) -> Answer<()> {
        self.call("PUT", "state", Some(object! { "on" => object! { "value" => on } })).map(drop)
    }

    pub fn show_scene(&self, name: &str) -> Answer<()> {
        self.call("PUT", "effects", Some(object! { "select" => name })).map(drop)
    }

    pub fn take_control(&self) -> Answer<()> {
        let write = object! { "command" => "display", "animType" => "extControl", "extControlVersion" => "v2" };
        self.call("PUT", "effects", Some(object! { "write" => write })).map(drop)
    }

    pub fn send(&self, leds: &[[u8; 3]]) {
        for packet in packets(leds) {
            let _ = self.udp.send_to(&packet, (self.ip.as_str(), UDP_PORT)); // Wi-Fi may drop for a moment
        }
    }
}

// ---------------------------------------------------------------- finding and pairing

fn neighbours(ip: &str) -> Vec<String> {
    #[cfg(feature = "testing")]
    if let Ok(list) = std::env::var("LIGHTSHOW_NEIGHBOURS") {
        return list.split_whitespace().map(String::from).collect();
    }
    let Some((network, _)) = ip.rsplit_once('.') else { return vec![] };
    (1..255).map(|n| format!("{network}.{n}")).collect()
}

/// Addresses on the local network that look like a Nanoleaf light. It knocks at many doors at once.
fn discover(near: &str) -> Vec<String> {
    let (all, next) = (neighbours(near), AtomicUsize::new(0));
    let search = || {
        let mut found = vec![];
        while let Some((i, ip)) = Some(next.fetch_add(1, Ordering::Relaxed)).and_then(|i| Some((i, all.get(i)?))) {
            if connect_to(ip, Duration::from_millis(700)).is_ok() {
                found.push((i, ip.clone()));
            }
        }
        found
    };
    let mut found = std::thread::scope(|scope| {
        let threads: Vec<_> = (0..all.len().min(64)).map(|_| scope.spawn(search)).collect();
        threads.into_iter().flat_map(|t| t.join().unwrap_or_default()).collect::<Vec<_>>()
    });
    found.sort();
    found.into_iter().map(|(_, ip)| ip).collect()
}

/// All lights on the home network. Nothing is sent to find this PC's own address, the socket only picks a route.
pub fn on_this_network() -> Vec<String> {
    let own = || -> io::Result<String> {
        let socket = UdpSocket::bind("0.0.0.0:0")?;
        socket.connect("192.0.2.1:9")?;
        Ok(socket.local_addr()?.ip().to_string())
    };
    own().map(|ip| discover(&ip)).unwrap_or_default()
}

/// The address and access key in the saved file, if the light is paired.
pub fn paired(config: &Json) -> Option<(&str, &str)> {
    let field = |key: &str| config.get(key).and_then(Json::text).filter(|v| !v.is_empty());
    Some((field("ip")?, field("token")?))
}

/// A working Lamp and what it says about itself. Looks around if the router gave it a new address.
pub fn connect((ip, token): (&str, &str)) -> Answer<(Lamp, Json)> {
    let mut lamp = Lamp::new(ip, token)?;
    match lamp.info() {
        Ok(info) => return Ok((lamp, info)),
        Err(Trouble::Network(_)) => (),
        Err(other) => return Err(other),
    }
    for ip in discover(ip) {
        lamp.ip = ip;
        if let Ok(info) = lamp.info() {
            return Ok((lamp, info));
        }
    }
    Err(Trouble::Fixable("Couldn't find the lamp. Check that it's plugged in and on the same Wi-Fi as this PC.".into()))
}

/// Asks the lights for an access key until one opens its 30 second pairing window.
pub fn pair(addresses: &[String], wait: Duration, cancelled: impl Fn() -> bool) -> Option<Json> {
    let end = Instant::now() + wait;
    while Instant::now() < end && !cancelled() {
        for ip in addresses {
            if let Ok(reply) = request(ip, "POST", "new", None)
                && let Some(token) = reply.get("auth_token").and_then(Json::text)
            {
                return Some(object! { "ip" => ip.as_str(), "token" => token });
            }
        }
        std::thread::sleep(Duration::from_millis(800));
    }
    None
}

// ---------------------------------------------------------------- asking for help

const PUBLIC: [&str; 4] = ["model", "firmwareVersion", "hardwareVersion", "manufacturer"];

/// The same answer without anything private.
fn without_private(answer: &Json, private: &[String]) -> Json {
    match answer {
        Json::Object(fields) => {
            let clean = |key: &str, value: &Json| if is_private_label(key) { HIDDEN.into() } else { without_private(value, private) };
            Json::Object(fields.iter().map(|(key, value)| (hide(key, private), clean(key, value))).collect())
        }
        Json::List(items) => Json::List(items.iter().map(|item| without_private(item, private)).collect()),
        Json::Text(text) => hide(text, private).into(),
        other => other.clone(),
    }
}

/// What the lamp answers, to send to someone who helps. It only reads, and hides whose lamp it is.
pub fn report(config: &Json) -> Answer<Json> {
    let Some(saved) = paired(config) else {
        return Err(Trouble::Fixable("Not paired yet. Open the panel and press Find my light.".into()));
    };
    let (lamp, info) = connect(saved)?;
    let raw = |path: &str| match lamp.call("GET", path, None) {
        Ok(answer) => answer,
        Err(Trouble::Unreadable(text)) => text.into(),
        Err(other) => other.to_string().into(),
    };
    let mut private: Vec<String> = [saved.0, saved.1, &lamp.ip].map(String::from).into();
    for (key, value) in info.object().into_iter().flatten() {
        if let Some(value) = value.text().filter(|_| !PUBLIC.contains(&key.as_str())) {
            private.push(value.into());
        }
    }
    let about = |key: &str| info.get(key).cloned().unwrap_or(Json::Null);
    Ok(object! {
        "model" => about("model"), "firmware" => about("firmwareVersion"),
        "length" => without_private(&raw("length"), &private), "scene" => without_private(&raw("effects/select"), &private),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn scene_names() {
        for (answer, name) in [
            (r#""Cozy Glow""#, "Cozy Glow"),
            (r#"{"select": "Cozy Glow"}"#, "Cozy Glow"),
            (r#"{"animName": "Cozy Glow"}"#, "Cozy Glow"),
            (r#"{"select": null, "animName": "x"}"#, ""),
            ("{}", ""),
            ("7", ""),
            (r#"["Cozy Glow"]"#, ""),
        ] {
            assert_eq!(scene_name(Json::parse(answer.as_bytes()).as_ref()), name);
        }
    }

    #[test]
    fn many_leds_take_more_packets() {
        let sent: Vec<_> = packets(&vec![[1, 2, 3]; 320]).collect();
        assert_eq!(sent.iter().map(Vec::len).collect::<Vec<_>>(), [1202, 1202, 162]);
        assert_eq!(sent[2][..10], [0, 20, 1, 44, 1, 2, 3, 0, 0, 0]);
    }

    /// Everything a light might send back.
    #[test]
    fn answers_of_all_kinds() {
        let address = format!("127.9.{}.{}", std::process::id() / 250 % 250, std::process::id() % 250 + 1);
        let listener = TcpListener::bind((address.as_str(), HTTP_PORT)).unwrap();
        let ok = |body: &str| Json::parse(body.as_bytes());
        let cases = [
            ("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n42junk", ok("42")),
            ("HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\ncontent-length:3\r\n\r\n\"a\"", ok("\"a\"")),
            ("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2;x=1\r\n{\"\r\n4\r\na\":1\r\n1\r\n}\r\n0\r\n\r\n", ok("{\"a\":1}")),
            ("HTTP/1.1 200 OK\r\n\r\n[1]", ok("[1]")),
            ("HTTP/1.1 204 No Content\r\n\r\n", Some(Json::Null)),
            ("HTTP/1.1 204 No Content\r\nContent-Length: 4\r\n\r\ntrue", ok("true")),
            ("HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nshort", None),
            ("HTTP/1.1 200 OK\r\nContent-Length: 99999999999\r\n\r\nshort", None),
            ("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n", None),
            ("HTTP/1.1 500 Oops\r\n\r\n", None),
            ("hello\r\n\r\n", None),
            ("", None),
        ];
        std::thread::scope(|scope| {
            scope.spawn(|| {
                for (reply, _) in &cases {
                    let (mut client, _) = listener.accept().unwrap();
                    let _ = client.read(&mut [0; 1024]);
                    client.write_all(reply.as_bytes()).unwrap();
                }
            });
            for (reply, wanted) in &cases {
                assert_eq!(request(&address, "GET", "x", None).ok(), *wanted, "{reply}");
            }
        });
        assert!(request("127.0.0.1", "GET", "key\r\nX: y", None).is_err());
    }
}
