#!/bin/bash
# Link the DND-respecting notify-send shim ahead of /usr/bin on PATH.
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
shim="$(cd -- "$script_dir/../../scripts" && pwd)/notify-send"
mkdir -p "$HOME/.local/bin"
ln -sfn "$shim" "$HOME/.local/bin/notify-send"
