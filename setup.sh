#!/bin/bash
# Project setup: installs the GUT test framework (not committed — addons/ is
# gitignored) and prepares the Godot import cache so tests run first try.
#
# Usage:
#   ./setup.sh            # install GUT if missing, refresh import cache
#   ./setup.sh --force    # reinstall GUT even if addons/gut exists
#   ./setup.sh --version v9.4.0   # pin a specific GUT release tag
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GUT_DIR="$ROOT/addons/gut"
TMP_DIR="$ROOT/tmp/setup"
FORCE=0
PIN_VERSION=""

while [[ $# -gt 0 ]]; do
	case "$1" in
		--force) FORCE=1; shift ;;
		--version) PIN_VERSION="${2:?--version needs a tag, e.g. v9.4.0}"; shift 2 ;;
		*) echo "unknown option: $1" >&2; exit 1 ;;
	esac
done

# --- GUT ---------------------------------------------------------------------

if [[ -d "$GUT_DIR" && $FORCE -eq 0 ]]; then
	echo "✓ GUT already installed at addons/gut (use --force to reinstall)"
else
	if [[ -n "$PIN_VERSION" ]]; then
		TAG="$PIN_VERSION"
	else
		echo "→ Looking up the latest GUT release..."
		TAG="$(curl -fsSL https://api.github.com/repos/bitwes/Gut/releases/latest \
			| python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')"
	fi
	echo "→ Installing GUT $TAG"
	mkdir -p "$TMP_DIR"
	curl -fsSL "https://github.com/bitwes/Gut/archive/refs/tags/$TAG.tar.gz" \
		-o "$TMP_DIR/gut.tar.gz"
	rm -rf "$TMP_DIR/extract"
	mkdir -p "$TMP_DIR/extract"
	tar -xzf "$TMP_DIR/gut.tar.gz" -C "$TMP_DIR/extract"
	EXTRACTED_GUT="$(find "$TMP_DIR/extract" -type d -path '*/addons/gut' | head -1)"
	if [[ -z "$EXTRACTED_GUT" ]]; then
		echo "✗ release archive did not contain addons/gut" >&2
		exit 1
	fi
	rm -rf "$GUT_DIR"
	mkdir -p "$ROOT/addons"
	cp -R "$EXTRACTED_GUT" "$GUT_DIR"
	rm -rf "$TMP_DIR"
	echo "✓ GUT $TAG installed to addons/gut"
fi

# --- Godot import cache --------------------------------------------------------

find_godot() {
	if command -v godot >/dev/null 2>&1; then
		command -v godot
		return
	fi
	for candidate in \
		"/Applications/Godot.app/Contents/MacOS/Godot" \
		"$HOME/Applications/Godot.app/Contents/MacOS/Godot"; do
		if [[ -x "$candidate" ]]; then
			echo "$candidate"
			return
		fi
	done
	echo ""
}

GODOT="$(find_godot)"
if [[ -z "$GODOT" ]]; then
	echo "⚠ Godot not found on PATH or in /Applications — install Godot 4.x, then run:"
	echo "    godot --headless --path . --import"
else
	echo "→ Refreshing the Godot import cache (registers GUT and class_name scripts)..."
	"$GODOT" --headless --path "$ROOT" --import >/dev/null 2>&1 || true
	echo "✓ Import cache ready"
fi

echo ""
echo "Setup complete. Next steps:"
echo "  ./run_tests.sh        # run the test suite"
echo "  open the project in Godot and press Run to play"
