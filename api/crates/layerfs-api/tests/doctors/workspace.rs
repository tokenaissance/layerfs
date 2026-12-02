//! `workspace.doctor` (call surface 2.0) through the call table against
//! temporary homes: its own node for a Workspace its Sandbox's daemon
//! lists (byte-equal to `sandbox.doctor`'s child), an id canonicalised to
//! the record's name, a recorded Workspace the daemon does not hold, the
//! blocks its Sandbox gives it, the two unreadable Sandbox records, and the
//! seven malformed handles.
use layerfs_api::home::{paths, process, write_entity, write_record};
use layerfs_home::json;
use layerfs_protocol::daemon::{Answer, Call, DaemonPhase, DaemonStatus, Reply, Request};
use layerfs_protocol::duplex;
use layerfs_protocol::sdk::SdkValue;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

static NEXT: AtomicU64 = AtomicU64::new(0);

fn t(text: &str) -> SdkValue {
    SdkValue::text(text)
}

fn list<'a>(value: &'a SdkValue, key: &str) -> &'a [SdkValue] {
    match value.get(key) {
        Some(SdkValue::List(items)) => items,
        _ => &[],
    }
}

fn id(n: u8) -> String {
    format!("{n:064x}")
}

fn tempdir(tag: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "layerfs-doctor-workspace-{tag}-{}-{}",
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    ));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

/// A home whose `home.init` ran; the folder is the home itself.
fn init(tag: &str) -> PathBuf {
    let home = tempdir(tag);
    layerfs_api::call(
        Some(crate::root::root_of(&home)),
        "home.init",
        SdkValue::map([]),
        &mut |_| {},
    )
    .unwrap();
    home
}

fn doctor(home: &Path, workspace: &str, detail: bool) -> Result<(SdkValue, Vec<SdkValue>), String> {
    let mut events = Vec::new();
    let mut args = vec![("workspace".to_owned(), t(workspace))];
    if detail {
        args.push(("detail".to_owned(), SdkValue::Bool(true)));
    }
    let answer = layerfs_api::call(
        Some(home),
        "workspace.doctor",
        SdkValue::Map(args),
        &mut |event| events.push(event),
    )
    .map_err(|refusal| format!("{}: {}", refusal.code, refusal.message))?;
    Ok((answer, events))
}

fn sandbox_doctor(home: &Path, detail: bool) -> (SdkValue, Vec<SdkValue>) {
    let mut events = Vec::new();
    let mut args = vec![("sandbox".to_owned(), t("sb"))];
    if detail {
        args.push(("detail".to_owned(), SdkValue::Bool(true)));
    }
    let answer = layerfs_api::call(
        Some(home),
        "sandbox.doctor",
        SdkValue::Map(args),
        &mut |event| events.push(event),
    )
    .unwrap_or_else(|refusal| panic!("{}: {}", refusal.code, refusal.message));
    (answer, events)
}

/// A home with Store `s` on `native`, project `s/p`, Sandbox `sb` on
/// `native` whose runtime is this test process, and the given Workspace
/// records. A Sandbox with no Store names no daemon.
fn native_home(tag: &str, stores: &[&str], workspaces: &[(u8, &str)]) -> PathBuf {
    let home = init(tag);
    for store in stores {
        write_entity(
            &paths::store_record(&home, store),
            &SdkValue::map([
                ("name", t(store)),
                ("kind", t("sqlite")),
                ("machine", t(layerfs_home::names::HOST_MACHINE)),
                ("binding", SdkValue::Bytes(vec![1; 16])),
                ("cursor", SdkValue::Bytes(vec![7; 32])),
            ]),
        )
        .unwrap();
        write_entity(
            &paths::project_record(&home, store, "p"),
            &SdkValue::map([("name", t("p"))]),
        )
        .unwrap();
    }
    let (start, boot) = process::me().unwrap();
    let daemons = (stores.iter())
        .map(|store| {
            SdkValue::map([
                ("store", t(store)),
                ("state", t("started")),
            ])
        })
        .collect();
    write_entity(
        &paths::sandbox_record(&home, "sb"),
        &SdkValue::map([
            ("layout", SdkValue::Int(4)),
            ("name", t("sb")),
            ("machine", t(layerfs_home::names::HOST_MACHINE)),
            ("id", t("sb")),
            ("daemons", SdkValue::List(daemons)),
            (
                "environment",
                SdkValue::map([
                    ("runtime", t("process")),
                    ("pid", SdkValue::Int(std::process::id().into())),
                    ("start", t(&start.to_string())),
                    ("boot", t(&format!("{boot:032x}"))),
                ]),
            ),
        ]),
    )
    .unwrap();
    for (n, name) in workspaces {
        write_entity(
            &paths::workspace_dir(&home, "sb").join(format!("{}.json", id(*n))),
            &SdkValue::map([
                ("id", t(&id(*n))),
                ("name", t(name)),
                ("project", t("p")),
                ("store", t("s")),
                ("branch", t("main")),
                ("path", t(&format!("/w/{name}"))),
                ("namespace", SdkValue::Int(1)),
            ]),
        )
        .unwrap();
    }
    home
}

/// Saves keys for a daemon at a fresh loopback port and, when `rows` is
/// `Some`, serves one doctor session there: ready, one page listing those
/// Workspaces, then the end of the session. `None` leaves nothing
/// listening on the saved port.
fn daemon(home: &Path, rows: Option<Vec<(u8, &str, bool)>>) -> std::thread::JoinHandle<()> {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let keys = SdkValue::map([
        ("endpoint", t(&listener.local_addr().unwrap().to_string())),
        ("secret", SdkValue::Bytes(vec![51; 32])),
        (
            "peer",
            SdkValue::Bytes(duplex::public_key(&[52; 32]).unwrap().to_vec()),
        ),
        ("instance", SdkValue::Bytes(vec![9; 32])),
    ]);
    let folder = paths::sandbox_dir(home, "sb").join("daemon").join("s");
    layerfs_home::disk::private_dir(folder.parent().unwrap()).unwrap();
    layerfs_home::disk::private_dir(&folder).unwrap();
    write_record(&folder.join("control.json"), &keys).unwrap();
    let Some(rows) = rows else {
        drop(listener);
        return std::thread::spawn(|| {});
    };
    let rows: Vec<(u8, String, bool)> = (rows.iter())
        .map(|(n, activity, mounted)| (*n, (*activity).to_owned(), *mounted))
        .collect();
    listener.set_nonblocking(true).unwrap();
    std::thread::spawn(move || {
        let until = Instant::now() + Duration::from_secs(5);
        let socket = loop {
            match listener.accept() {
                Ok((socket, _)) => break socket,
                Err(_) if Instant::now() < until => std::thread::sleep(Duration::from_millis(2)),
                Err(_) => return,
            }
        };
        socket.set_nonblocking(false).unwrap();
        socket
            .set_read_timeout(Some(Duration::from_secs(3)))
            .unwrap();
        let peer = duplex::public_key(&[51; 32]).unwrap();
        let Ok(mut channel) = duplex::accept(socket, &[52; 32], peer) else {
            return;
        };
        let total = rows.len() as i64;
        while let Ok(bytes) = channel.receive.receive() {
            let call = Call::decode(bytes).unwrap();
            let reply = match &call.request {
                Request::Hello(_) => Reply::Hello(DaemonStatus {
                    instance: [9; 32],
                    phase: DaemonPhase::ControlReady,
                    overlay_sqlite: Some("fixture-sqlite".into()),
                    store_sqlite: Some("fixture-sqlite".into()),
                }),
                Request::Sdk(sdk) => {
                    assert_eq!(sdk.method, "sandbox.doctor_workspaces");
                    let listed = (rows.iter())
                        .map(|(n, activity, mounted)| {
                            SdkValue::map([
                                ("workspace", t(&id(*n))),
                                ("activity", t(activity)),
                                ("mounted", SdkValue::Bool(*mounted)),
                            ])
                        })
                        .collect();
                    Reply::Sdk(SdkValue::map([
                        ("generation", t("0000000000000001")),
                        ("total", SdkValue::Int(total)),
                        ("next_offset", SdkValue::Null),
                        ("workspaces", SdkValue::List(listed)),
                    ]))
                }
                Request::EndSession => Reply::SessionEnded,
                other => panic!("the doctor sends only reads: {other:?}"),
            };
            let end = matches!(reply, Reply::SessionEnded);
            let answer = Answer { id: call.id, reply }.encode().unwrap();
            if channel.send.send(&answer).is_err() || end {
                let _ = channel.receive.receive();
                return;
            }
        }
    })
}

#[test]
fn a_listed_workspace_is_one_node_equal_to_the_sandbox_s_child() {
    let home = native_home("listed", &["s"], &[(1, "agent"), (2, "build")]);
    let server = daemon(&home, Some(vec![(1, "idle", true), (2, "failed", true)]));
    let (short, events) = doctor(&home, "sb:agent", false).unwrap();
    server.join().unwrap();
    assert_eq!(json::print(&short), r#"{"ok":true}"#);
    // one event, the Workspace itself: no `workspaces` phase
    let phases: Vec<(String, i64, i64)> = (events.iter())
        .map(|event| {
            let event = event.get("progress").unwrap();
            (
                event.get_text("phase").unwrap().to_owned(),
                event.get_int("done").unwrap(),
                event.get_int("total").unwrap(),
            )
        })
        .collect();
    assert_eq!(phases, [("self".to_owned(), 1, 1)]);
    let short_node = events[0].get("progress").unwrap().get("node").unwrap();
    assert_eq!(short_node.get_text("workspace"), Some("sb:agent"));

    let server = daemon(&home, Some(vec![(1, "idle", true), (2, "failed", true)]));
    let (long, _) = doctor(&home, "sb:agent", true).unwrap();
    server.join().unwrap();
    let node = json::print(long.get("tree").unwrap());
    assert_eq!(
        node,
        r#"{"workspace":"sb:agent","status":"ok","coverage":"shallow","checks":[{"check":"workspace.mounted","outcome":"pass","from":null},{"check":"workspace.activity","outcome":"pass","from":null}],"blocked_by":null,"reason":null}"#
    );
    // byte-equal to the child the Sandbox's doctor gives the same Workspace
    let server = daemon(&home, Some(vec![(1, "idle", true), (2, "failed", true)]));
    let (sandbox, _) = sandbox_doctor(&home, true);
    server.join().unwrap();
    let tree = sandbox.get("tree").unwrap();
    let child = (list(tree, "workspaces").iter())
        .find(|node| node.get_text("workspace") == Some("sb:agent"))
        .unwrap();
    assert_eq!(json::print(child), node);
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn a_64_hex_id_is_named_by_its_record_and_a_missing_one_by_its_daemon_row() {
    let home = native_home("id", &["s"], &[(1, "agent"), (2, "build")]);
    let server = daemon(&home, Some(vec![(1, "idle", true)]));
    let (short, _) = doctor(&home, &format!("sb:{}", id(1)), false).unwrap();
    server.join().unwrap();
    assert_eq!(json::print(&short), r#"{"ok":true}"#);
    let server = daemon(&home, Some(vec![(1, "idle", true)]));
    let (long, _) = doctor(&home, &format!("sb:{}", id(1)), true).unwrap();
    server.join().unwrap();
    assert_eq!(
        long.get("tree").unwrap().get_text("workspace"),
        Some("sb:agent")
    );
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn a_recorded_workspace_the_daemon_does_not_hold_is_an_error_with_the_unmount_fix() {
    let home = native_home("unlisted", &["s"], &[(1, "agent"), (2, "build")]);
    let server = daemon(&home, Some(vec![(2, "idle", true)]));
    let (short, _) = doctor(&home, "sb:agent", false).unwrap();
    server.join().unwrap();
    assert_eq!(
        json::print(&short),
        r#"{"findings":[{"workspace":"sb:agent","check":"workspace.mounted","severity":"error","message":"on record, but its daemon does not hold it","fix":"layerfs workspace unmount sb:agent --discard --force"}]}"#
    );
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn a_lost_daemon_blocks_it_by_its_sandbox() {
    let home = native_home("lost", &["s"], &[(1, "agent")]);
    daemon(&home, None).join().unwrap();
    let (short, _) = doctor(&home, "sb:agent", false).unwrap();
    assert_eq!(
        json::print(&short),
        r#"{"not_checked":[{"workspace":"sb:agent","blocked_by":{"sandbox":"sb","reason":"not_answering"}}]}"#
    );
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn a_sandbox_that_names_no_daemon_leaves_it_waiting_on_that_sandbox() {
    let home = native_home("no-daemon", &[], &[(1, "agent")]);
    let (short, _) = doctor(&home, "sb:agent", false).unwrap();
    assert_eq!(
        json::print(&short),
        r#"{"not_checked":[{"workspace":"sb:agent","blocked_by":{"sandbox":"sb","reason":"not_answering"}}]}"#
    );
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn an_unreadable_or_wrong_version_sandbox_record_is_reported_not_refused() {
    let home = init("records");
    std::fs::create_dir_all(home.join("sandbox").join("worn").join("workspace")).unwrap();
    std::fs::write(
        home.join("sandbox").join("worn").join("record.json"),
        b"not json",
    )
    .unwrap();
    std::fs::create_dir_all(home.join("sandbox").join("stale").join("workspace")).unwrap();
    write_record(
        &paths::sandbox_record(&home, "stale"),
        &SdkValue::map([("v", SdkValue::Int(1)), ("name", t("stale"))]),
    )
    .unwrap();
    for sandbox in ["worn", "stale"] {
        let (short, _) = doctor(&home, &format!("{sandbox}:dev"), false)
            .unwrap_or_else(|why| panic!("{sandbox}: {why}"));
        assert_eq!(
            json::print(&short),
            format!(
                r#"{{"not_checked":[{{"workspace":"{sandbox}:dev","blocked_by":{{"sandbox":"{sandbox}","reason":"not_answering"}}}}]}}"#
            ),
            "{sandbox}"
        );
    }
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn the_seven_malformed_handles_are_invalid_input_on_an_initialised_home() {
    let home = init("handles");
    // the decoy a buggy `sandbox/../record.json` join would read for `..:dev`
    std::fs::create_dir_all(home.join("sandbox")).unwrap();
    std::fs::write(home.join("record.json"), b"{}").unwrap();
    for handle in ["box", "box:", ":dev", "box:/w/dev", "/etc:dev", "..:dev", "Dev:dev"] {
        let why = doctor(&home, handle, false).unwrap_err();
        assert!(why.starts_with("InvalidInput: "), "{handle}: {why}");
    }
    let why = doctor(&home, "sb:missing", false).unwrap_err();
    assert!(why.starts_with("NotFound: "), "{why}");
    let _ = std::fs::remove_dir_all(home);
}

#[test]
fn a_stopped_machine_blocks_it_without_a_socket() {
    let home = init("stopped");
    let (start, boot) = process::me().unwrap();
    write_entity(
        &paths::sandbox_record(&home, "sb"),
        &SdkValue::map([
            ("layout", SdkValue::Int(4)),
            ("name", t("sb")),
            ("machine", t("docker")),
            ("id", t("sb")),
            (
                "daemons",
                SdkValue::List(vec![SdkValue::map([("store", t("s")), ("state", t("started"))])]),
            ),
            (
                "environment",
                SdkValue::map([
                    ("runtime", t("process")),
                    ("pid", SdkValue::Int(std::process::id().into())),
                    ("start", t(&start.to_string())),
                    ("boot", t(&format!("{boot:032x}"))),
                ]),
            ),
        ]),
    )
    .unwrap();
    write_entity(
        &paths::workspace_dir(&home, "sb").join(format!("{}.json", id(1))),
        &SdkValue::map([
            ("id", t(&id(1))),
            ("name", t("agent")),
            ("project", t("p")),
            ("store", t("s")),
            ("branch", t("main")),
            ("path", t("/w/agent")),
            ("namespace", SdkValue::Int(1)),
        ]),
    )
    .unwrap();
    // no daemon keys at all: a bug that probes would fail differently
    let (short, _) = doctor(&home, "sb:agent", false).unwrap();
    assert_eq!(
        json::print(&short),
        r#"{"not_checked":[{"workspace":"sb:agent","blocked_by":{"machine":"docker","reason":"stopped"}}]}"#
    );
    let _ = std::fs::remove_dir_all(home);
}
