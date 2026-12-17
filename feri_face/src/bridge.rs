use serde::{Deserialize, Serialize};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread;

#[derive(Debug, Clone, Deserialize)]
pub struct MemoryItem {
    pub kind: String,
    pub text: String,
    #[allow(dead_code)]
    pub ts: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct AuditItem {
    #[allow(dead_code)]
    pub ts: String,
    pub tool: String,
    pub decision: String,
    pub reason: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(tag = "type")]
pub enum MindEvent {
    #[serde(rename = "state")]
    State { state: String },
    #[serde(rename = "token")]
    Token {
        #[serde(default)]
        id: String,
        text: String,
    },
    #[serde(rename = "message_done")]
    MessageDone {
        #[serde(default)]
        id: String,
        text: String,
    },
    #[serde(rename = "status")]
    Status {
        model: String,
        tokens_today: u64,
        cost_est: f64,
        memories: usize,
    },
    #[serde(rename = "memory_view")]
    MemoryView { items: Vec<MemoryItem> },
    #[serde(rename = "audit_view")]
    AuditView { items: Vec<AuditItem> },
    #[serde(rename = "error")]
    Error {
        #[allow(dead_code)]
        #[serde(default)]
        id: String,
        message: String,
    },
    #[serde(skip)]
    Offline,
}

#[derive(Debug, Serialize)]
#[serde(tag = "type")]
pub enum FaceCommand {
    #[serde(rename = "user_message")]
    UserMessage { id: String, text: String },
    #[serde(rename = "command")]
    Command {
        name: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        args: Option<serde_json::Value>,
    },
    #[serde(rename = "shutdown")]
    Shutdown,
}

pub fn find_repo_root() -> PathBuf {
    if Path::new("feri_mind").exists() {
        PathBuf::from(".")
    } else if Path::new("../feri_mind").exists() {
        PathBuf::from("..")
    } else {
        std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
    }
}

fn python_executable() -> String {
    if let Ok(p) = std::env::var("FERI_PYTHON") {
        if !p.trim().is_empty() {
            return p;
        }
    }
    if cfg!(windows) {
        "python".to_string()
    } else {
        "python3".to_string()
    }
}

pub struct MindBridge {
    child: Child,
    stdin: BufWriter<ChildStdin>,
    rx: Receiver<MindEvent>,
}

impl MindBridge {
    pub fn spawn() -> Result<Self, String> {
        let py = python_executable();
        let root = find_repo_root();
        let mut child = Command::new(&py)
            .args(["-m", "feri_mind", "--stdio"])
            .current_dir(&root)
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .map_err(|e| format!("Failed to spawn {py}: {e}"))?;

        let stdin = child.stdin.take().ok_or("Missing child stdin")?;
        let stdout = child.stdout.take().ok_or("Missing child stdout")?;
        let (tx, rx): (Sender<MindEvent>, Receiver<MindEvent>) = mpsc::channel();

        thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for line in reader.lines() {
                match line {
                    Ok(l) => {
                        let trimmed = l.trim();
                        if trimmed.is_empty() {
                            continue;
                        }
                        if let Ok(ev) = serde_json::from_str::<MindEvent>(trimmed) {
                            if tx.send(ev).is_err() {
                                break;
                            }
                        }
                    }
                    Err(_) => break,
                }
            }
            let _ = tx.send(MindEvent::Offline);
        });

        Ok(Self {
            child,
            stdin: BufWriter::new(stdin),
            rx,
        })
    }

    pub fn send(&mut self, cmd: &FaceCommand) -> Result<(), String> {
        let line = serde_json::to_string(cmd).map_err(|e| e.to_string())?;
        self.stdin
            .write_all(line.as_bytes())
            .and_then(|_| self.stdin.write_all(b"\n"))
            .and_then(|_| self.stdin.flush())
            .map_err(|e| format!("Write error: {e}"))
    }

    pub fn try_recv(&mut self) -> Option<MindEvent> {
        self.rx.try_recv().ok()
    }

    pub fn is_alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }

    pub fn shutdown(&mut self) {
        let _ = self.send(&FaceCommand::Shutdown);
        let _ = self.child.wait();
    }
}
