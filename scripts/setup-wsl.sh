#!/usr/bin/env bash
# Reproducible local environment for Escapement (WSL2 / Linux, x86-64).
# Installs into $EDA_ROOT (default ~/eda), on the Linux filesystem:
#   - OSS CAD Suite, pinned release (yosys, iverilog, verilator, sby, ...)
#   - Python 3.11 venv (matches CI) with the test requirements (cocotb)
#   - Icarus Verilog 13.0, built from its release tag as CI builds it
# Idempotent: re-running skips what is already present. Versions are recorded in
# scripts/versions.txt. Usage:  bash scripts/setup-wsl.sh  then  source ~/eda/env.sh
set -euo pipefail

OSS_CAD_RELEASE=2026-10-04
OSS_CAD_ASSET=oss-cad-suite-linux-x64-20261004.tgz
PYTHON_VERSION=3.11
IVERILOG_TAG=v13_0
EDA_ROOT=${EDA_ROOT:-$HOME/eda}
REPO=$(cd "$(dirname "$0")/.." && pwd)

mkdir -p "$EDA_ROOT"

if [ ! -x "$EDA_ROOT/oss-cad-suite/bin/yosys" ]; then
  echo "== OSS CAD Suite $OSS_CAD_RELEASE"
  curl -fsSL -o "$EDA_ROOT/oss.tgz" \
    "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/$OSS_CAD_RELEASE/$OSS_CAD_ASSET"
  tar -C "$EDA_ROOT" -xzf "$EDA_ROOT/oss.tgz"
  rm "$EDA_ROOT/oss.tgz"
fi

if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "== uv (via pipx)"
  pipx install uv
fi
UV=$(command -v uv || echo "$HOME/.local/bin/uv")

if [ ! -x "$EDA_ROOT/venv/bin/python" ]; then
  echo "== Python $PYTHON_VERSION venv"
  "$UV" python install "$PYTHON_VERSION"
  "$UV" venv -q -p "$PYTHON_VERSION" "$EDA_ROOT/venv"
fi
"$UV" pip install -q -p "$EDA_ROOT/venv/bin/python" -r "$REPO/test/requirements.txt"

# OSS CAD Suite's iverilog/vvp wrappers force PYTHONHOME to its bundled Python
# and cocotb build, which breaks the venv's pinned cocotb. So cocotb runs on an
# iverilog of its own, 13.0 built from its tag as CI does (.github/actions/iverilog):
# the distribution's 12.0 gives X on the PDK's standard-cell models (docs/05-TOOLCHAIN.md).
if [ "$(cat "$EDA_ROOT/iverilog/.tag" 2>/dev/null)" != "$IVERILOG_TAG" ]; then
  echo "== Icarus Verilog $IVERILOG_TAG (for cocotb)"
  sudo apt-get update -qq && sudo apt-get install -y -qq git build-essential autoconf gperf flex bison
  SRC=$(mktemp -d)
  git clone -q --depth 1 -b "$IVERILOG_TAG" https://github.com/steveicarus/iverilog "$SRC"
  (cd "$SRC" && sh autoconf.sh && ./configure -q --prefix="$EDA_ROOT/iverilog" && make -s -j"$(nproc)" && make -s install)
  rm -rf "$SRC"
  echo "$IVERILOG_TAG" > "$EDA_ROOT/iverilog/.tag"
fi
mkdir -p "$EDA_ROOT/bin"
ln -sf "$EDA_ROOT/iverilog/bin/iverilog" "$EDA_ROOT/bin/iverilog"
ln -sf "$EDA_ROOT/iverilog/bin/vvp" "$EDA_ROOT/bin/vvp"

cat > "$EDA_ROOT/env.sh" <<EOF
# source this file: venv, the iverilog above, then OSS CAD Suite (yosys, sby, verilator)
export PATH="$EDA_ROOT/venv/bin:$EDA_ROOT/bin:$EDA_ROOT/oss-cad-suite/bin:\$PATH"
EOF

# shellcheck disable=SC1091
source "$EDA_ROOT/env.sh"
echo "== versions"
yosys -V
iverilog -V 2>&1 | head -1 || true  # head closes the pipe early (SIGPIPE under pipefail)
verilator --version
python --version
python -c "import cocotb; print('cocotb', cocotb.__version__)"
