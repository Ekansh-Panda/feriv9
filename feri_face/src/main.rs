mod bridge;
mod orb;

use bridge::{find_repo_root, FaceCommand, MindBridge, MindEvent};
use eframe::egui::{self, Color32, Margin, RichText, Rounding, Stroke};
use serde::Deserialize;
use std::time::{Duration, Instant};

const BG: Color32 = Color32::from_rgb(11, 14, 20);
const PANEL: Color32 = Color32::from_rgb(17, 21, 31);
const USER_BUBBLE: Color32 = Color32::from_rgb(26, 34, 51);
const FERI_BUBBLE: Color32 = Color32::from_rgb(16, 24, 38);
const ACCENT: Color32 = Color32::from_rgb(46, 91, 255);
const TEXT: Color32 = Color32::from_rgb(230, 234, 242);
const MUTED: Color32 = Color32::from_rgb(138, 147, 166);

#[derive(Deserialize)]
struct ConfigSummary {
    #[serde(default)]
    base_url: String,
    #[serde(default)]
    model: String,
    #[serde(default = "default_env_name")]
    api_key_env: String,
    #[serde(default)]
    api_key: String,
}

fn default_env_name() -> String {
    "FERI_API_KEY".to_string()
}

struct SettingsInfo {
    base_url: String,
    model: String,
    key_set: bool,
}

fn load_settings_info() -> SettingsInfo {
    let path = find_repo_root().join("config.json");
    if let Ok(raw) = std::fs::read_to_string(path) {
        if let Ok(cfg) = serde_json::from_str::<ConfigSummary>(&raw) {
            let env_set = std::env::var(&cfg.api_key_env)
                .map(|v| !v.trim().is_empty())
                .unwrap_or(false);
            let key_set = env_set || !cfg.api_key.trim().is_empty();
            return SettingsInfo {
                base_url: cfg.base_url,
                model: cfg.model,
                key_set,
            };
        }
    }
    SettingsInfo {
        base_url: "https://api.deepseek.com/v1".to_string(),
        model: "deepseek-chat".to_string(),
        key_set: false,
    }
}

struct ChatMessage {
    id: String,
    is_user: bool,
    text: String,
    created_at: Instant,
}

struct FeriApp {
    bridge: Option<MindBridge>,
    offline: bool,
    state: String,
    model: String,
    tokens_today: u64,
    cost_est: f64,
    memories: usize,
    messages: Vec<ChatMessage>,
    input_text: String,
    next_id: u64,
    started_at: Instant,
    show_settings: bool,
    settings: SettingsInfo,
}

impl FeriApp {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        let mut visuals = egui::Visuals::dark();
        visuals.panel_fill = BG;
        visuals.window_fill = PANEL;
        visuals.extreme_bg_color = PANEL;
        visuals.widgets.noninteractive.fg_stroke = Stroke::new(1.0_f32, TEXT);
        cc.egui_ctx.set_visuals(visuals);

        let settings = load_settings_info();
        let (bridge, offline) = match MindBridge::spawn() {
            Ok(b) => (Some(b), false),
            Err(_) => (None, true),
        };

        Self {
            bridge,
            offline,
            state: "idle".to_string(),
            model: settings.model.clone(),
            tokens_today: 0,
            cost_est: 0.0,
            memories: 0,
            messages: Vec::new(),
            input_text: String::new(),
            next_id: 1,
            started_at: Instant::now(),
            show_settings: false,
            settings,
        }
    }

    fn reconnect(&mut self) {
        if let Some(mut b) = self.bridge.take() {
            b.shutdown();
        }
        match MindBridge::spawn() {
            Ok(b) => {
                self.bridge = Some(b);
                self.offline = false;
                self.state = "idle".to_string();
            }
            Err(e) => {
                self.offline = true;
                self.push_system_msg(format!("Reconnect failed: {e}"));
            }
        }
    }

    fn push_system_msg(&mut self, text: String) {
        self.messages.push(ChatMessage {
            id: format!("sys_{}", self.next_id),
            is_user: false,
            text,
            created_at: Instant::now(),
        });
        self.next_id += 1;
    }

    fn send_command(&mut self, cmd: FaceCommand) {
        if let Some(b) = self.bridge.as_mut() {
            if b.send(&cmd).is_err() {
                self.offline = true;
                self.state = "idle".to_string();
            }
        } else {
            self.offline = true;
        }
    }

    fn send_input(&mut self) {
        let trimmed = self.input_text.trim().to_string();
        if trimmed.is_empty() {
            return;
        }
        self.input_text.clear();

        if let Some(rest) = trimmed.strip_prefix('/') {
            let mut parts = rest.splitn(2, ' ');
            let cmd_name = parts.next().unwrap_or("").trim().to_lowercase();
            let arg_str = parts.next().unwrap_or("").trim();
            if cmd_name.is_empty() {
                return;
            }
            let args = if cmd_name == "forget" && !arg_str.is_empty() {
                Some(serde_json::json!({ "query": arg_str }))
            } else {
                None
            };
            self.send_command(FaceCommand::Command {
                name: cmd_name,
                args,
            });
            return;
        }

        let id = format!("u{}", self.next_id);
        self.next_id += 1;
        self.messages.push(ChatMessage {
            id: id.clone(),
            is_user: true,
            text: trimmed.clone(),
            created_at: Instant::now(),
        });
        self.send_command(FaceCommand::UserMessage { id, text: trimmed });
    }

    fn poll_bridge(&mut self) {
        let mut events = Vec::new();
        if let Some(b) = self.bridge.as_mut() {
            while let Some(ev) = b.try_recv() {
                events.push(ev);
            }
            if !b.is_alive() && !self.offline {
                events.push(MindEvent::Offline);
            }
        }

        for ev in events {
            match ev {
                MindEvent::State { state } => {
                    self.state = state;
                }
                MindEvent::Token { id, text } => {
                    if let Some(m) = self.messages.iter_mut().rev().find(|m| !m.is_user && m.id == id)
                    {
                        m.text.push_str(&text);
                    } else {
                        self.messages.push(ChatMessage {
                            id,
                            is_user: false,
                            text,
                            created_at: Instant::now(),
                        });
                    }
                }
                MindEvent::MessageDone { id, text } => {
                    if let Some(m) = self.messages.iter_mut().rev().find(|m| !m.is_user && m.id == id)
                    {
                        if !text.is_empty() {
                            m.text = text;
                        }
                    } else if !text.is_empty() {
                        self.messages.push(ChatMessage {
                            id,
                            is_user: false,
                            text,
                            created_at: Instant::now(),
                        });
                    }
                }
                MindEvent::Status {
                    model,
                    tokens_today,
                    cost_est,
                    memories,
                } => {
                    self.model = model;
                    self.tokens_today = tokens_today;
                    self.cost_est = cost_est;
                    self.memories = memories;
                }
                MindEvent::MemoryView { items } => {
                    if items.is_empty() {
                        self.push_system_msg("Memory is empty.".to_string());
                    } else {
                        let lines: Vec<String> = items
                            .iter()
                            .take(15)
                            .map(|it| format!("[{}] {}", it.kind, it.text))
                            .collect();
                        self.push_system_msg(format!("Memories ({}):\n{}", items.len(), lines.join("\n")));
                    }
                }
                MindEvent::AuditView { items } => {
                    if items.is_empty() {
                        self.push_system_msg("Audit log is empty.".to_string());
                    } else {
                        let lines: Vec<String> = items
                            .iter()
                            .take(15)
                            .map(|it| format!("{} -> {} ({})", it.tool, it.decision, it.reason))
                            .collect();
                        self.push_system_msg(format!("Audit ({}):\n{}", items.len(), lines.join("\n")));
                    }
                }
                MindEvent::Error { id: _, message } => {
                    self.push_system_msg(format!("Error: {message}"));
                }
                MindEvent::Offline => {
                    self.offline = true;
                    self.state = "idle".to_string();
                }
            }
        }
    }
}

impl eframe::App for FeriApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.poll_bridge();

        if ctx.input(|i| i.key_pressed(egui::Key::Escape)) {
            self.send_command(FaceCommand::Command {
                name: "stop".to_string(),
                args: None,
            });
        }

        let t = self.started_at.elapsed().as_secs_f32();
        let any_fading = self
            .messages
            .iter()
            .any(|m| m.created_at.elapsed().as_secs_f32() < 0.22);

        if self.state == "thinking" || self.state == "speaking" || any_fading {
            ctx.request_repaint_after(Duration::from_millis(16));
        } else {
            ctx.request_repaint_after(Duration::from_millis(100));
        }

        egui::TopBottomPanel::top("top_bar")
            .frame(egui::Frame::none().fill(PANEL).inner_margin(Margin::symmetric(14.0, 10.0)))
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    orb::paint(ui, &self.state, t);
                    ui.add_space(8.0);
                    ui.vertical(|ui| {
                        ui.label(RichText::new("FERI").strong().size(16.0).color(TEXT));
                        ui.label(
                            RichText::new(format!("{}  •  {}", self.state, self.model))
                                .size(12.0)
                                .color(MUTED),
                        );
                    });
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if ui.button("Settings").clicked() {
                            self.show_settings = !self.show_settings;
                        }
                    });
                });
            });

        if self.offline {
            egui::TopBottomPanel::top("offline_banner")
                .frame(
                    egui::Frame::none()
                        .fill(Color32::from_rgb(70, 24, 28))
                        .inner_margin(Margin::symmetric(14.0, 8.0)),
                )
                .show(ctx, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(RichText::new("Mind offline").strong().color(TEXT));
                        if ui.button("Reconnect").clicked() {
                            self.reconnect();
                        }
                    });
                });
        }

        if self.show_settings {
            egui::SidePanel::right("settings_drawer")
                .resizable(false)
                .default_width(260.0)
                .frame(egui::Frame::none().fill(PANEL).inner_margin(Margin::same(14.0)))
                .show(ctx, |ui| {
                    ui.label(RichText::new("Settings (read-only)").strong().color(TEXT));
                    ui.add_space(10.0);
                    ui.label(RichText::new("Base URL").size(12.0).color(MUTED));
                    ui.label(RichText::new(&self.settings.base_url).color(TEXT));
                    ui.add_space(8.0);
                    ui.label(RichText::new("Model").size(12.0).color(MUTED));
                    ui.label(RichText::new(&self.settings.model).color(TEXT));
                    ui.add_space(8.0);
                    ui.label(RichText::new("API Key").size(12.0).color(MUTED));
                    let status_text = if self.settings.key_set {
                        "set"
                    } else {
                        "not set (mock mode)"
                    };
                    ui.label(RichText::new(status_text).color(ACCENT));
                });
        }

        egui::TopBottomPanel::bottom("bottom_bar")
            .frame(egui::Frame::none().fill(PANEL).inner_margin(Margin::symmetric(14.0, 10.0)))
            .show(ctx, |ui| {
                let mut enter_pressed = false;
                ui.input_mut(|i| {
                    if i.key_pressed(egui::Key::Enter) && !i.modifiers.shift {
                        enter_pressed = i.consume_key(egui::Modifiers::NONE, egui::Key::Enter);
                    }
                });

                ui.horizontal(|ui| {
                    let edit = egui::TextEdit::multiline(&mut self.input_text)
                        .desired_rows(2)
                        .desired_width(ui.available_width() - 78.0)
                        .hint_text("Message Feri… (Enter to send, Shift+Enter newline, Esc stop)");
                    let resp = ui.add(edit);
                    if enter_pressed && (resp.has_focus() || resp.lost_focus()) {
                        self.send_input();
                    }

                    let send_btn = egui::Button::new(RichText::new("Send").color(TEXT)).fill(ACCENT);
                    if ui.add_sized([68.0, 40.0], send_btn).clicked() {
                        self.send_input();
                    }
                });

                ui.add_space(6.0);
                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new(format!(
                            "Tokens today: {}  •  Est: ${:.4}  •  Memories: {}",
                            self.tokens_today, self.cost_est, self.memories
                        ))
                        .size(11.5)
                        .color(MUTED),
                    );
                });
            });

        egui::CentralPanel::default()
            .frame(egui::Frame::none().fill(BG).inner_margin(Margin::symmetric(16.0, 12.0)))
            .show(ctx, |ui| {
                egui::ScrollArea::vertical()
                    .stick_to_bottom(true)
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        for msg in &self.messages {
                            let alpha = (msg.created_at.elapsed().as_secs_f32() / 0.2).clamp(0.0, 1.0);
                            let fill = if msg.is_user { USER_BUBBLE } else { FERI_BUBBLE }
                                .gamma_multiply(alpha);
                            let txt_col = TEXT.gamma_multiply(alpha);

                            ui.with_layout(
                                if msg.is_user {
                                    egui::Layout::right_to_left(egui::Align::TOP)
                                } else {
                                    egui::Layout::left_to_right(egui::Align::TOP)
                                },
                                |ui| {
                                    egui::Frame::none()
                                        .fill(fill)
                                        .rounding(Rounding::same(12.0))
                                        .inner_margin(Margin::symmetric(12.0, 8.0))
                                        .show(ui, |ui| {
                                            ui.set_max_width(560.0);
                                            ui.label(RichText::new(&msg.text).color(txt_col));
                                        });
                                },
                            );
                            ui.add_space(8.0);
                        }
                    });
            });
    }

    fn on_exit(&mut self, _gl: Option<&eframe::glow::Context>) {
        if let Some(mut b) = self.bridge.take() {
            b.shutdown();
        }
    }
}

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([900.0, 640.0])
            .with_min_inner_size([720.0, 520.0])
            .with_title("Feri"),
        ..Default::default()
    };
    eframe::run_native(
        "Feri",
        options,
        Box::new(|cc| Box::new(FeriApp::new(cc))),
    )
}
