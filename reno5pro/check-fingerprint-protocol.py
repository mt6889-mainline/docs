#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run Denial's actual session dispatch against headless Wayland clients.

The controller and authorization environment are stubbed. No display, sensor,
credentials or running compositor is used. --revision REV tests an earlier
dispatch implementation for a before/after comparison.
"""
from pathlib import Path
import os
import resource
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[2]
repo = root / 'denial'
source = 'compositor/src/bin/deniald/fingerprint_presentation.rs'
if len(sys.argv) == 3 and sys.argv[1] == '--revision':
    revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', '--verify',
                                        sys.argv[2] + '^{commit}'], text=True).strip()
    text = subprocess.check_output(['git', '-C', str(repo), 'show', revision + ':' + source], text=True)
elif sys.argv[1:]:
    raise SystemExit('usage: check-fingerprint-protocol.py [--revision REV]')
else:
    text = (repo / source).read_text()
dispatch = text[text.index('impl Dispatch<DenialFingerprintManagerV1, Arc<Profile>>'):
                text.index('impl Dispatch<DenialFingerprintSessionV1, ()>')]
work = root / '.work/fingerprint-gnss/protocol-check'
(work / 'src').mkdir(parents=True, exist_ok=True)
shutil.copyfile(repo / 'compositor/protocol/denial-fingerprint-v1.xml', work / 'fingerprint.xml')
(work / 'Cargo.toml').write_text('''[package]
name = "mt6889-fingerprint-protocol-check"
version = "0.1.0"
edition = "2021"
[workspace]
[dependencies]
wayland-server = "=0.31.13"
wayland-client = "=0.31.14"
wayland-backend = "=0.3.15"
wayland-scanner = "=0.31.10"
[profile.dev]
debug = 0
incremental = false
''')
prefix = r'''
#![allow(dead_code)]
use std::{sync::{Arc, atomic::{AtomicBool, Ordering}}, time::{Duration, Instant}, os::unix::net::UnixStream};
use wayland_server::{Client, DataInit, Dispatch, Display, DisplayHandle, GlobalDispatch, New, Resource};
mod server {
    use wayland_server;
    use wayland_server::protocol::*;
    pub mod __interfaces {
        use wayland_server::protocol::__interfaces::*;
        wayland_scanner::generate_interfaces!("fingerprint.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_server_code!("fingerprint.xml");
}
mod client {
    use wayland_client;
    use wayland_client::protocol::*;
    pub mod __interfaces {
        use wayland_client::protocol::__interfaces::*;
        wayland_scanner::generate_interfaces!("fingerprint.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_client_code!("fingerprint.xml");
}
use server::denial_fingerprint_manager_v1::{self as manager, DenialFingerprintManagerV1};
use server::denial_fingerprint_session_v1::DenialFingerprintSessionV1;
struct Profile { sensor: String, output: String, panel_width: u32, panel_height: u32, x: i32, y: i32, width: u32, height: u32, max_duration_ms: u32 }
struct Auth(bool);
impl wayland_backend::server::ClientData for Auth {}
fn authorized(client: &Client, _: &DisplayHandle) -> bool { client.get_data::<Auth>().unwrap().0 }
#[derive(Default)]
struct Session { contact: Option<()> }
#[derive(Default)]
struct Controller { session: Session, resource: Option<DenialFingerprintSessionV1>, profile: Option<Arc<Profile>>, display: Option<DisplayHandle> }
impl Controller { fn new_client(&mut self) -> Result<(), ()> { Ok(()) } }
#[derive(Default)]
struct RuntimeState { fingerprint: Controller }
impl GlobalDispatch<DenialFingerprintManagerV1, Arc<Profile>> for RuntimeState {
    fn bind(_: &mut Self, _: &DisplayHandle, _: &Client, resource: New<DenialFingerprintManagerV1>, profile: &Arc<Profile>, init: &mut DataInit<'_, Self>) { init.init(resource, profile.clone()); }
}
impl Dispatch<DenialFingerprintSessionV1, ()> for RuntimeState {
    fn request(_: &mut Self, _: &Client, _: &DenialFingerprintSessionV1, _: server::denial_fingerprint_session_v1::Request, _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Self>) {}
}
'''
suffix = r'''
#[derive(Default)]
struct ClientState { configured: usize }
impl wayland_client::Dispatch<wayland_client::protocol::wl_registry::WlRegistry, wayland_client::globals::GlobalListContents> for ClientState {
    fn event(_: &mut Self, _: &wayland_client::protocol::wl_registry::WlRegistry, _: wayland_client::protocol::wl_registry::Event, _: &wayland_client::globals::GlobalListContents, _: &wayland_client::Connection, _: &wayland_client::QueueHandle<Self>) {}
}
wayland_client::delegate_noop!(ClientState: ignore client::denial_fingerprint_manager_v1::DenialFingerprintManagerV1);
impl wayland_client::Dispatch<client::denial_fingerprint_session_v1::DenialFingerprintSessionV1, ()> for ClientState {
    fn event(state: &mut Self, _: &client::denial_fingerprint_session_v1::DenialFingerprintSessionV1, event: client::denial_fingerprint_session_v1::Event, _: &(), _: &wayland_client::Connection, _: &wayland_client::QueueHandle<Self>) {
        if let client::denial_fingerprint_session_v1::Event::Configured { .. } = event { state.configured += 1; }
    }
}
fn exercise(allow: bool, sensor: &str, busy: bool, error: Option<u32>) {
    let (server, client) = UnixStream::pair().unwrap();
    let mut display = Display::<RuntimeState>::new().unwrap();
    let mut handle = display.handle();
    handle.insert_client(server, Arc::new(Auth(allow))).unwrap();
    let profile = Arc::new(Profile { sensor: "goodix-g3s".into(), output: "DSI-1".into(), panel_width: 1080, panel_height: 2400, x: 445, y: 2112, width: 190, height: 190, max_duration_ms: 3000 });
    handle.create_global::<RuntimeState, DenialFingerprintManagerV1, _>(2, profile);
    drop(handle);
    let stop = Arc::new(AtomicBool::new(false));
    let stopping = stop.clone();
    let thread = std::thread::spawn(move || {
        let mut state = RuntimeState::default();
        let deadline = Instant::now() + Duration::from_secs(5);
        while !stopping.load(Ordering::Relaxed) && Instant::now() < deadline {
            display.dispatch_clients(&mut state).unwrap();
            display.flush_clients().unwrap();
            std::thread::sleep(Duration::from_millis(1));
        }
    });
    let connection = wayland_client::Connection::from_socket(client).unwrap();
    let (globals, mut queue) = wayland_client::globals::registry_queue_init::<ClientState>(&connection).unwrap();
    let qh = queue.handle();
    let manager: client::denial_fingerprint_manager_v1::DenialFingerprintManagerV1 = globals.bind(&qh, 2..=2, ()).unwrap();
    let mut state = ClientState::default();
    let _first = if busy {
        let first = manager.get_session("goodix-g3s".into(), &qh, ());
        queue.roundtrip(&mut state).unwrap();
        Some(first)
    } else { None };
    let session = manager.get_session(sensor.into(), &qh, ());
    let result = queue.roundtrip(&mut state);
    let protocol_error = connection.protocol_error();
    if result.is_ok() { session.destroy(); let _ = queue.roundtrip(&mut state); }
    stop.store(true, Ordering::Relaxed);
    assert!(thread.join().is_ok(), "server panicked while rejecting a session request");
    match error {
        Some(code) => {
            assert!(result.is_err(), "invalid session was accepted");
            let protocol_error = protocol_error.expect("protocol rejection required");
            assert_eq!(protocol_error.code, code);
            assert_eq!(protocol_error.object_interface, "denial_fingerprint_manager_v1");
        }
        None => { result.unwrap(); assert_eq!(state.configured, 1); }
    }
}
#[test] fn accepts_valid_sensor() { exercise(true, "goodix-g3s", false, None); }
#[test] fn rejects_wrong_sensor_without_panicking() { exercise(true, "/etc/denial/fingerprint.json", false, Some(2)); }
#[test] fn rejects_unauthorized_client_without_panicking() { exercise(false, "goodix-g3s", false, Some(0)); }
#[test] fn rejects_busy_session_without_panicking() { exercise(true, "goodix-g3s", true, Some(1)); }
'''
(work / 'src/lib.rs').write_text(prefix + dispatch + suffix)
env = {**os.environ, 'TMPDIR': str(root / '.work/tmp'),
       'CARGO_HOME': str(root / '.work/md/cargo'),
       'CARGO_TARGET_DIR': str(work / 'target'), 'CARGO_BUILD_JOBS': '4'}
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
subprocess.run(['cargo', 'test', '--manifest-path', str(work / 'Cargo.toml')], env=env, check=True, timeout=90)
