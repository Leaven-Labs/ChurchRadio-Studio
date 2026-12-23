#!/bin/bash
# Test ChurchRadio Studio on your own Mac (Apple silicon), when GitHub has no Mac free:
#
#   bash tools/test_on_mac.sh
#
# Runs the unit tests, builds the app and tests the built app: both speech engines (Parakeet with MLX on
# macOS 15 or newer) and every window. Needs python3.12, ffmpeg and git (brew install python@3.12 ffmpeg git).
# It installs nothing, publishes nothing and does not use your own settings: the packages, the app and its
# settings stay in build/mac-test. Only the speech models go where the app keeps them (/Users/Shared/ChurchRadio
# Studio/models; about 3.7 GB, downloaded once).
set -uo pipefail
cd "$(dirname "$0")/.."
work="$PWD/build/mac-test"
report="$work/report.txt"
for t in python3.12 ffmpeg ffprobe git; do
    command -v "$t" >/dev/null || { echo "$t is missing. Run: brew install python@3.12 ffmpeg git"; exit 1; }
done
mkdir -p "$work/data"
export CHURCHRADIO_DATA_DIR="$work/data" QT_QPA_PLATFORM=offscreen
{
    echo "ChurchRadio Studio, Mac test of $(git rev-parse --short HEAD)$(git diff --quiet HEAD || echo ' (changed)')"
    echo "macOS $(sw_vers -productVersion 2>/dev/null || echo '?'), $(uname -m)"
} | tee "$report"

failed=0
# step NAME TEXT COMMAND...: run it, show its output, and pass only if it ends well and says TEXT.
step() {
    local name=$1 text=$2 log="$work/step.log" code
    shift 2
    echo "=== $name"
    "$@" 2>&1 | tee "$log"
    code=${PIPESTATUS[0]}
    if [ "$code" -eq 0 ] && grep -q -- "$text" "$log"; then
        echo "PASS  $name" >> "$report"
    else
        echo "FAIL  $name (exit code $code)" >> "$report"
        tail -25 "$log" | sed 's/^/      /' >> "$report"
        failed=1
        return 1
    fi
    grep -E "runs on|MLX could" "$log" | sed 's/^/      /' >> "$report"
    return 0
}

packages() {
    python3.12 -m venv "$work/venv" &&
    "$work/venv/bin/python" -m pip install -q -r requirements.txt -r requirements-build.txt && echo "packages: OK"
}
app="$work/dist/ChurchRadio Studio.app/Contents/MacOS/ChurchRadio-Studio"
[ "$(uname)" = Darwin ] || app="$work/dist/ChurchRadio-Studio/ChurchRadio-Studio"  # to try this script on Linux
build() {
    "$work/venv/bin/pyinstaller" -y --log-level WARN --distpath "$work/dist" --workpath "$work/pyinstaller" \
        ChurchRadio-Studio.spec && [ -x "$app" ] && echo "app: OK"
}

if step "Packages" "packages: OK" packages; then
    step "Unit tests" "^OK" "$work/venv/bin/python" -m unittest discover -s tests
    if step "Build the app" "app: OK" build; then
        step "The app with Parakeet" "selftest: OK" "$app" --selftest parakeet
        step "The app with Whisper" "selftest: OK" "$app" --selftest
        step "Every window" "uitest: OK" "$app" --uitest
    fi
fi
echo
echo "================ RESULT ================"
[ "$failed" -eq 0 ] && echo "ALL PASSED" >> "$report" || echo "SOMETHING FAILED" >> "$report"
cat "$report"
echo "(also in $report)"
exit "$failed"
