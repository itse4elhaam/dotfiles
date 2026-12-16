#!/bin/sh
set -eu

scripts_dir=$(dirname -- "$(readlink -f -- "$0")")
launcher="$scripts_dir/work-chat/work-chat"
legacy_launcher="$HOME/workspace/coding/skills/discord/work-chat"
bin_dir="$HOME/.local/bin"
link="$bin_dir/work-chat"
venv="$HOME/.local/share/truedevs-chat/venv"
python="$venv/bin/python"
mcp_version=1.30.0

if [ ! -x "$launcher" ]; then
    printf 'Work chat launcher is missing or is not executable: %s\n' "$launcher" >&2
    exit 1
fi

if [ -L "$link" ]; then
    target=$(readlink -m -- "$link")
    case "$target" in
        "$launcher"|"$legacy_launcher") ;;
        *) printf 'Work chat link points to an unexpected path: %s\n' "$target" >&2; exit 1 ;;
    esac
elif [ -e "$link" ]; then
    printf 'Work chat installation would overwrite an existing file: %s\n' "$link" >&2
    exit 1
fi

if [ ! -x "$python" ]; then
    mkdir -p -- "$(dirname -- "$venv")"
    uv venv --allow-existing "$venv"
fi
if ! "$python" -c 'import sys; from importlib.metadata import version; sys.exit(version("mcp") != sys.argv[1])' "$mcp_version" 2>/dev/null; then
    uv pip install --python "$python" "mcp==$mcp_version"
fi

mkdir -p -- "$bin_dir"
if [ -L "$link" ]; then
    target=$(readlink -m -- "$link")
    case "$target" in
        "$launcher") exit 0 ;;
        "$legacy_launcher") ln -sfnT -- "$launcher" "$link"; exit 0 ;;
    esac
fi
ln -sT -- "$launcher" "$link"
