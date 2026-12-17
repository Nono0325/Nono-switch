//! Rack Master v12.0 — Ultra-Lightweight Rust Edge Agent (`rack-agent-rs`)
//!
//! Zero external crate dependencies: compiles to a single tiny binary (~400 KB–1 MB),
//! consumes ~2–3 MB RSS and <0.3% CPU on Jetson Nano / Raspberry Pi 4.
//!
//! Security:
//! - Fail-Closed `X-Rack-Agent-Token` constant-time verification for all control actions
//! - Optional `RACK_BOOTSTRAP_PIN` & `RACK_MASTER_ALLOW_IP` enforcement on `/api/pair`
//! - No wildcard CORS headers

use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream, UdpSocket};
use std::path::PathBuf;
use std::process::Command;
use std::sync::{Arc, RwLock};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const AGENT_VERSION: &str = "3.0.0-rs";
const DEFAULT_PORT: u16 = 9100;
const BEACON_PORT: u16 = 9102;

struct AgentState {
    id: String,
    name: String,
    token_file: PathBuf,
    token: RwLock<String>,
    bootstrap_pin: String,
    allow_ips: Vec<String>,
    fail_closed: bool,
}

fn ct_eq(a: &str, b: &str) -> bool {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    if ab.len() != bb.len() {
        return false;
    }
    let mut diff: u8 = 0;
    for (x, y) in ab.iter().zip(bb.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

fn read_hostname() -> String {
    fs::read_to_string("/etc/hostname")
        .unwrap_or_else(|_| "rack-rust-node".to_string())
        .trim()
        .to_string()
}

fn read_mem_info() -> (f64, f64, f64) {
    let content = fs::read_to_string("/proc/meminfo").unwrap_or_default();
    let mut total_kb: f64 = 0.0;
    let mut avail_kb: f64 = 0.0;
    for line in content.lines() {
        if line.starts_with("MemTotal:") {
            total_kb = line.split_whitespace().nth(1).and_then(|v| v.parse().ok()).unwrap_or(0.0);
        } else if line.starts_with("MemAvailable:") {
            avail_kb = line.split_whitespace().nth(1).and_then(|v| v.parse().ok()).unwrap_or(0.0);
        }
    }
    if total_kb <= 0.0 {
        return (4.0, 0.5, 12.5);
    }
    let used_kb = (total_kb - avail_kb).max(0.0);
    let total_gb = (total_kb / 1048576.0 * 100.0).round() / 100.0;
    let used_gb = (used_kb / 1048576.0 * 100.0).round() / 100.0;
    let pct = ((used_kb / total_kb) * 1000.0).round() / 10.0;
    (total_gb, used_gb, pct)
}

fn read_cpu_percent() -> f64 {
    fn sample() -> Option<(u64, u64)> {
        let s = fs::read_to_string("/proc/stat").ok()?;
        let line = s.lines().next()?;
        let nums: Vec<u64> = line.split_whitespace().skip(1).filter_map(|x| x.parse().ok()).collect();
        if nums.len() < 4 {
            return None;
        }
        let idle = nums[3] + nums.get(4).copied().unwrap_or(0);
        let total: u64 = nums.iter().sum();
        Some((idle, total))
    }
    if let Some((i1, t1)) = sample() {
        thread::sleep(Duration::from_millis(80));
        if let Some((i2, t2)) = sample() {
            let dt = t2.saturating_sub(t1) as f64;
            let di = i2.saturating_sub(i1) as f64;
            if dt > 0.0 {
                return (((dt - di) / dt) * 1000.0).round() / 10.0;
            }
        }
    }
    0.0
}

fn read_temp_c() -> f64 {
    for path in &[
        "/sys/class/thermal/thermal_zone0/temp",
        "/sys/class/thermal/thermal_zone1/temp",
    ] {
        if let Ok(raw) = fs::read_to_string(path) {
            if let Ok(milli) = raw.trim().parse::<f64>() {
                if milli > 1000.0 {
                    return (milli / 100.0).round() / 10.0;
                } else if milli > 0.0 {
                    return (milli * 10.0).round() / 10.0;
                }
            }
        }
    }
    0.0
}

fn read_uptime_secs() -> u64 {
    fs::read_to_string("/proc/uptime")
        .ok()
        .and_then(|s| s.split_whitespace().next()?.parse::<f64>().ok())
        .map(|v| v as u64)
        .unwrap_or(0)
}

fn json_escape(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

fn build_status_json(state: &AgentState) -> String {
    let cpu = read_cpu_percent();
    let (mem_total, mem_used, mem_pct) = read_mem_info();
    let temp_c = read_temp_c();
    let uptime = read_uptime_secs();
    let paired = !state.token.read().unwrap().is_empty();
    let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs();

    format!(
        "{{\"id\":\"{}\",\"name\":\"{}\",\"type\":\"rpi_worker\",\"agent_version\":\"{}\",\"runtime\":\"rust\",\"online\":true,\"paired\":{},\"cpu_percent\":{},\"memory\":{{\"total_gb\":{},\"used_gb\":{},\"percent\":{}}},\"temp_c\":{},\"uptime_secs\":{},\"timestamp\":{},\"capabilities\":[\"worker\",\"rust_agent\"]}}",
        json_escape(&state.id),
        json_escape(&state.name),
        AGENT_VERSION,
        paired,
        cpu,
        mem_total,
        mem_used,
        mem_pct,
        temp_c,
        uptime,
        ts
    )
}

fn verify_token(state: &AgentState, provided: &str) -> bool {
    let tok = state.token.read().unwrap();
    if tok.is_empty() {
        return !state.fail_closed;
    }
    if provided.is_empty() {
        return false;
    }
    ct_eq(provided.trim(), tok.as_str())
}

fn extract_json_field(body: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let idx = body.find(&needle)?;
    let rest = &body[idx + needle.len()..];
    let colon = rest.find(':')?;
    let val_part = rest[colon + 1..].trim_start();
    if !val_part.starts_with('"') {
        return None;
    }
    let inner = &val_part[1..];
    let end = inner.find('"')?;
    Some(inner[..end].to_string())
}

fn write_http(stream: &mut TcpStream, status: &str, body: &str) {
    let resp = format!(
        "HTTP/1.1 {}\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        status,
        body.as_bytes().len(),
        body
    );
    let _ = stream.write_all(resp.as_bytes());
}

fn handle_client(mut stream: TcpStream, state: Arc<AgentState>) {
    let _ = stream.set_read_timeout(Some(Duration::from_secs(4)));
    let peer_ip = stream
        .peer_addr()
        .map(|a| a.ip().to_string())
        .unwrap_or_default();

    let mut buf = [0u8; 8192];
    let n = match stream.read(&mut buf) {
        Ok(n) if n > 0 => n,
        _ => return,
    };
    let req_str = String::from_utf8_lossy(&buf[..n]);
    let mut lines = req_str.lines();
    let req_line = lines.next().unwrap_or("");
    let mut parts = req_line.split_whitespace();
    let method = parts.next().unwrap_or("GET");
    let raw_path = parts.next().unwrap_or("/");
    let path = raw_path.split('?').next().unwrap_or("/");

    let mut header_token = String::new();
    for line in req_str.split("\r\n").skip(1) {
        if line.is_empty() {
            break;
        }
        if let Some((k, v)) = line.split_once(':') {
            if k.eq_ignore_ascii_case("X-Rack-Agent-Token") {
                header_token = v.trim().to_string();
            }
        }
    }
    let body = req_str.split("\r\n\r\n").nth(1).unwrap_or("");

    if method == "GET" && path == "/api/status" {
        let json = build_status_json(&state);
        write_http(&mut stream, "200 OK", &json);
        return;
    }

    if method == "GET" && path == "/api/version" {
        let paired = !state.token.read().unwrap().is_empty();
        let json = format!(
            "{{\"agent_version\":\"{}\",\"id\":\"{}\",\"runtime\":\"rust\",\"paired\":{}}}",
            AGENT_VERSION,
            json_escape(&state.id),
            paired
        );
        write_http(&mut stream, "200 OK", &json);
        return;
    }

    if method == "POST" && path == "/api/pair" {
        if !state.allow_ips.is_empty()
            && !state.allow_ips.iter().any(|ip| ip == &peer_ip)
            && peer_ip != "127.0.0.1"
            && peer_ip != "::1"
        {
            write_http(&mut stream, "403 Forbidden", "{\"detail\":\"Master IP not allowed\"}");
            return;
        }
        let currently_paired = !state.token.read().unwrap().is_empty();
        if currently_paired {
            if !verify_token(&state, &header_token) {
                write_http(&mut stream, "401 Unauthorized", "{\"detail\":\"Agent already paired\"}");
                return;
            }
        } else if !state.bootstrap_pin.is_empty() && !ct_eq(&header_token, &state.bootstrap_pin) {
            write_http(&mut stream, "401 Unauthorized", "{\"detail\":\"Invalid bootstrap PIN\"}");
            return;
        }
        if let Some(new_tok) = extract_json_field(body, "agent_token") {
            if new_tok.trim().len() >= 8 {
                let clean = new_tok.trim().to_string();
                *state.token.write().unwrap() = clean.clone();
                let _ = fs::write(&state.token_file, &clean);
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    let _ = fs::set_permissions(&state.token_file, fs::Permissions::from_mode(0o600));
                }
                let ok_json = format!(
                    "{{\"status\":\"paired\",\"id\":\"{}\",\"agent_version\":\"{}\"}}",
                    json_escape(&state.id),
                    AGENT_VERSION
                );
                write_http(&mut stream, "200 OK", &ok_json);
                return;
            }
        }
        write_http(&mut stream, "400 Bad Request", "{\"detail\":\"Invalid agent_token\"}");
        return;
    }

    if method == "POST" {
        if !verify_token(&state, &header_token) {
            write_http(&mut stream, "401 Unauthorized", "{\"detail\":\"Unauthorized Agent Token (Fail-Closed)\"}");
            return;
        }
        if path == "/api/reboot" {
            let _ = Command::new("sudo").args(["-n", "reboot"]).spawn();
            write_http(&mut stream, "200 OK", "{\"status\":\"rebooting\"}");
            return;
        }
        if path == "/api/poweroff" {
            let _ = Command::new("sudo").args(["-n", "poweroff"]).spawn();
            write_http(&mut stream, "200 OK", "{\"status\":\"powering_off\"}");
            return;
        }
    }

    write_http(&mut stream, "404 Not Found", "{\"detail\":\"Not Found\"}");
}

fn spawn_udp_beacon(state: Arc<AgentState>, port: u16) {
    thread::spawn(move || {
        let sock = match UdpSocket::bind("0.0.0.0:0") {
            Ok(s) => s,
            Err(_) => return,
        };
        let _ = sock.set_broadcast(true);
        loop {
            let msg = format!(
                "{{\"id\":\"{}\",\"name\":\"{}\",\"type\":\"rpi_worker\",\"port\":{},\"agent_version\":\"{}\",\"capabilities\":[\"worker\",\"rust_agent\"]}}",
                json_escape(&state.id),
                json_escape(&state.name),
                port,
                AGENT_VERSION
            );
            let _ = sock.send_to(msg.as_bytes(), format!("255.255.255.255:{}", BEACON_PORT));
            thread::sleep(Duration::from_secs(15));
        }
    });
}

fn main() {
    let port: u16 = env::var("AGENT_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(DEFAULT_PORT);
    let hostname = read_hostname();
    let id = env::var("AGENT_ID").unwrap_or_else(|_| hostname.clone());
    let name = env::var("AGENT_NAME").unwrap_or_else(|_| hostname.clone());
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
    let token_file = PathBuf::from(
        env::var("AGENT_TOKEN_FILE").unwrap_or_else(|_| format!("{}/.rack-agent-token", home)),
    );
    let initial_token = env::var("AGENT_TOKEN")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .or_else(|| fs::read_to_string(&token_file).ok().map(|s| s.trim().to_string()))
        .unwrap_or_default();
    let bootstrap_pin = env::var("RACK_BOOTSTRAP_PIN").unwrap_or_default().trim().to_string();
    let allow_ips: Vec<String> = env::var("RACK_MASTER_ALLOW_IP")
        .unwrap_or_default()
        .split(',')
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .collect();
    let fail_closed = env::var("RACK_AGENT_FAIL_CLOSED")
        .map(|v| !matches!(v.trim().to_lowercase().as_str(), "0" | "false" | "no"))
        .unwrap_or(true);

    let state = Arc::new(AgentState {
        id,
        name,
        token_file,
        token: RwLock::new(initial_token),
        bootstrap_pin,
        allow_ips,
        fail_closed,
    });

    spawn_udp_beacon(Arc::clone(&state), port);

    let bind_addr = format!("0.0.0.0:{}", port);
    let listener = TcpListener::bind(&bind_addr).expect("Failed to bind agent port");
    eprintln!(
        "[rack-agent-rs {}] listening on {} (fail_closed={})",
        AGENT_VERSION, bind_addr, state.fail_closed
    );

    for stream in listener.incoming().flatten() {
        let st = Arc::clone(&state);
        thread::spawn(move || handle_client(stream, st));
    }
}
