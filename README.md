# Feri v0.1

Feri is a lightweight personal AI companion built for low-RAM PCs (4 GB total RAM budget: Python mind ≤ 120 MB, Rust UI ≤ 80 MB).

## Setup

1. **Python 3.10+**:
   ```bash
   pip install requests pytest
   ```
2. **Rust**:
   - Install `rustup` from https://rustup.rs/
   - On Windows (4 GB PC), choose the **`x86_64-pc-windows-gnu`** host toolchain so you don't need multi-GB Visual Studio Build Tools. (`eframe` uses default `glow`/OpenGL features.)
   - First `cargo build --release` takes ~3–6 minutes.

## Running

### Mock mode (no API key, no internet)
- **Windows (PowerShell):**
  ```powershell
  $env:FERI_PROVIDER="mock"
  .\run.ps1
  ```
- **Linux / macOS:**
  ```bash
  FERI_PROVIDER=mock ./run.sh
  ```
- **Terminal-only fallback (`--cli`):**
  ```bash
  FERI_PROVIDER=mock python -m feri_mind --cli
  ```

### Real provider mode
Set `FERI_API_KEY` and edit `config.json` (`base_url` and `model`):

| Provider | `base_url` | `model` example |
|---|---|---|
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| Gemini (OpenAI-compat) | `https://generativelanguage.googleapis.com/v1beta/openai/` | `gemini-2.5-flash` |
| OpenRouter | `https://openrouter.ai/api/v1` | any chat model |
| Ollama (local, later) | `http://localhost:11434/v1` | key can be `"ollama"` |

Then run `./run.ps1` or `./run.sh` (with `FERI_PROVIDER` unset, `config.json` `"provider": "auto"` uses your key automatically).

## Commands
- `/stop` (or `Esc` in GUI) — stop current generation mid-stream
- `/memory` — view stored facts and episodes
- `/audit` — view tool gateway audit log
- `/forget <query>` — mark matching facts invalid (append-only, never deletes lines)

## RAM Budget
- `feri_mind` (Python stdlib + `requests`): ≤ 120 MB RSS
- `feri_face` (Rust `eframe`/`egui` `glow`): ≤ 80 MB RSS
- Combined target: ≤ 250 MB

## What's NOT in v0.1
v0.1 is a **chat companion only** (talk, remember, stay safe):
- No desktop control
- No web browsing
- No shell command execution
- No voice / audio
