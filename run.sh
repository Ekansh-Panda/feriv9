#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
  echo "Error: python3/python not found in PATH." >&2
  exit 1
fi
if ! command -v cargo >/dev/null 2>&1; then
  echo "Error: cargo not found in PATH." >&2
  exit 1
fi

export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8

cd "$ROOT/feri_face"
exec cargo run --release
