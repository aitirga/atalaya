set shell := ["bash", "-euo", "pipefail", "-c"]
set dotenv-load := true

# List the commands
default:
    @just --list

# Install the dependencies
[group('Setup')]
setup:
    uv sync
    just nutrition-model
    @test -f .env || { cp .env.example .env && chmod 600 .env && echo "Created .env: add HA_URL and HA_TOKEN to use your own house."; }

# Run against the Home Assistant in .env (the demo house when it has no token) on :8099
[group('Development')]
dev:
    cd atalaya && uv run python -m atalaya_server

# Run the invented demo house on :8099, whatever .env says
[group('Development')]
demo:
    cd atalaya && ATALAYA_DEMO=1 uv run python -m atalaya_server

# Reopen the local piano exercise and its last saved arrangement, without house data or AI
[group('Development')]
ensayo-preview port="18218":
    PYTHONPATH=atalaya uv run python tools/ensayo_preview.py {{quote(port)}}

# Try a fresh exercise on another port without reading or changing the saved arrangement
[group('Development')]
ensayo-temporal port="18220":
    PYTHONPATH=atalaya uv run python tools/ensayo_preview.py {{quote(port)}} --temporary

# Render the launcher and Home Assistant icons from the vector mark (requires librsvg)
[group('Development')]
app-icons:
    #!/usr/bin/env bash
    set -euo pipefail
    cd atalaya
    # Launchers apply their own corner masks. Keep the whole beacon inside the Android safe circle.
    render_icon() {
        sed -e 's/ rx="112"//' -e "s|<g id=\"beacon\">|<g transform=\"$2\">|" web/static/icon.svg |
            rsvg-convert --width "$1" --height "$1" --output "$3"
    }
    render_icon 180 'scale(1)' web/static/icons/touch-180.png
    render_icon 192 'scale(1)' web/static/icons/icon-192.png
    render_icon 512 'scale(1)' web/static/icons/icon-512.png
    render_icon 512 'translate(32 32) scale(.875)' web/static/icons/maskable-512.png
    render_icon 256 'scale(1)' icon.png
    cp icon.png logo.png

# Lint, check formatting and run the tests (Python's, and the page's with Node)
[group('Checks')]
check:
    uv run ruff check .
    uv run ruff format --check .
    uv run pytest -q
    node --test tests/js/*.test.mjs

# Check the songbook, rehearsal, microphone, drum machine and safe client updates
[group('Checks')]
check-cancionero:
    uv run pytest -q tests/test_songs*.py
    node --test tests/js/songs*.test.mjs tests/js/updates.test.mjs

# Test rehearsal, offline drafts and updates to audio and MIDI devices with simulated inputs
[group('Checks')]
probar-ensayo:
    uv run --with playwright pytest -q tests/browser_songs.py

# Measure tempo and score following against the local piano samples (requires ffmpeg)
[group('Checks')]
medir-atril:
    node tools/songbook_bench.mjs

# Check the assistant, saved views, connected sources, tournaments and web updates
[group('Checks')]
check-views:
    uv run pytest -q tests/test_assistant.py tests/test_made.py tests/test_view_sources.py tests/test_esports*.py tests/test_pandascore.py
    node --test tests/js/esports*.test.mjs tests/js/howto.test.mjs tests/js/updates.test.mjs

# Format the Python code
[group('Checks')]
format:
    uv run ruff check --fix .
    uv run ruff format .

# Rebuild the list of new integrations from tools/build_catalog.py
[group('Data')]
catalog:
    uv run python tools/build_catalog.py

# Export the Spanish Alexa interaction model without credentials or household data
[group('Data')]
alexa-model:
    @mkdir -p .data
    @PYTHONPATH=atalaya uv run python -c 'import json; from atalaya_server.alexa_model import interaction_model; print(json.dumps(interaction_model(), ensure_ascii=False, indent=2))' > .data/atalaya-es-ES.json
    @printf '%s\n' 'Saved .data/atalaya-es-ES.json'

# Copy in the AI's phases of bertso sessions (tools/bertso_phases.py: <youtube id>.json or <session>.json), checked first
[group('Data')]
bertso-phases folder:
    PYTHONPATH=atalaya uv run python -c 'import shutil, sys; from pathlib import Path; from atalaya_server import bertso; [print(p.name, "skipped" if not bertso.ai_phases(p.stem, p.parent) else shutil.copy(p, bertso.PHASES)) for p in sorted(Path(sys.argv[1]).glob("*.json"))]' {{quote(folder)}}

# Make the Siri shortcuts for the shopping list, one per phrase, signed on a Mac (just siri-shortcut http://homeassistant.local:8099)
[group('Data')]
siri-shortcut address:
    uv run python tools/siri_shortcut.py {{quote(address)}}

# Build the Home Assistant app image locally, as the Supervisor would (docker or podman)
[group('Home Assistant app')]
image arch="amd64":
    $(command -v docker || command -v podman) build --platform linux/{{arch}} -t atalaya:dev atalaya

# Run that image as Home Assistant would, against the demo house, on :8099
[group('Home Assistant app')]
image-run: image
    $(command -v docker || command -v podman) run --rm -p 127.0.0.1:8099:8099 -e ATALAYA_DEMO=1 -e ATALAYA_HOST=0.0.0.0 atalaya:dev

# Publish what is on main: GitHub waits for CI on that commit, then writes the version (just release 0.2.0 "What changed")
[group('Release')]
release version notes:
    #!/usr/bin/env bash
    set -euo pipefail
    test -z "$(git status --porcelain)" || { echo "Commit or stash your changes first." >&2; exit 1; }
    git fetch -q origin main
    test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" || { echo "Push main first: the release is made from what is on GitHub." >&2; exit 1; }
    since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    gh workflow run release.yml -f version={{quote(version)}} -f notes={{quote(notes)}}
    run=""
    for _ in $(seq 1 30); do
        run="$(gh run list --workflow release.yml --event workflow_dispatch --limit 1 --json databaseId,createdAt \
            --jq ".[] | select(.createdAt >= \"$since\") | .databaseId")"
        [ -n "$run" ] && break
        sleep 2
    done
    [ -n "$run" ] || { echo "The release run did not start; see 'just runs'." >&2; exit 1; }
    gh run watch "$run" --exit-status --interval 3 > /dev/null || { gh run view "$run" --log-failed | tail -40; exit 1; }
    git pull -q --ff-only origin main
    echo "Released {{version}}. Home Assistant will offer the update; 'just deploy' installs it now."

# Check, push to dev and main, release and install at home, in one go (just ship 0.2.0 "What changed")
[group('Release')]
ship version notes:
    #!/usr/bin/env bash
    set -euo pipefail
    branch="$(git branch --show-current)"
    [ "$branch" = dev ] || [ "$branch" = main ] || { echo "Ship from dev or main (this is $branch)." >&2; exit 1; }
    test -z "$(git status --porcelain)" || { echo "Commit or stash your changes first." >&2; exit 1; }
    git fetch -q origin
    git merge-base --is-ancestor origin/main HEAD || { echo "main has commits this branch lacks: git merge --ff-only origin/main, or rebase." >&2; exit 1; }
    just check > /dev/null || { just check; exit 1; }
    started=$SECONDS
    # One push for both: CI starts on each, and the release takes whichever passes first.
    git push -q --atomic origin HEAD:refs/heads/dev HEAD:refs/heads/main
    just release {{quote(version)}} {{quote(notes)}}
    # The release commit lives on main: dev follows it, so the next ship is a fast-forward again.
    git merge -q --ff-only origin/main
    git push -q origin HEAD:refs/heads/dev HEAD:refs/heads/main
    other=$([ "$branch" = dev ] && echo main || echo dev)
    if git show-ref -q "refs/heads/$other" && git merge-base --is-ancestor "$other" HEAD; then
        git branch -f "$other" HEAD 2>/dev/null || true  # left alone if it is checked out in another worktree
    fi
    echo "On GitHub in $((SECONDS - started)) s; installing at home..."
    just deploy
    echo "Shipped {{version}} in $((SECONDS - started)) s."

# Make the Home Assistant in .env fetch and install the newest release now (same network, admin HA_TOKEN)
[group('Release')]
deploy:
    uv run python tools/deploy.py

# Install the command that publishes reports in Atalaya (atalaya-publica) in ~/.local/bin
[group('Data')]
publica-install:
    install -m 755 tools/atalaya_publica.py ~/.local/bin/atalaya-publica

# Show the last CI and release runs
[group('Release')]
runs:
    gh run list --limit 8

# List audio outputs on the computer paired to the Echo Studio
[group('Audio')]
echo-outputs:
    @uvx --from sendspin==9.1.0 sendspin audio-devices list

# Play Sendspin on the exact Bluetooth output name, with optional timing correction in ms
[group('Audio')]
echo-bridge output="Echo Studio" delay="0":
    @uv run --no-project --with sendspin==9.1.0 python tools/echo_bridge.py {{quote(output)}} --delay={{quote(delay)}}

# Generate a one-minute sync track without playing it
[group('Audio')]
echo-track:
    @uv run --no-project --with numpy python tools/echo_sync.py generate .data/atalaya-sync.wav

# Compare Echo and HomePod arrivals in a phone recording (requires ffmpeg)
[group('Audio')]
echo-measure recording:
    #!/usr/bin/env bash
    set -euo pipefail
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    ffmpeg -nostdin -loglevel error -i {{quote(recording)}} -vn -ac 1 -ar 16000 -c:a pcm_s16le "$tmp/take.wav"
    uv run --no-project --with numpy python tools/echo_sync.py measure "$tmp/take.wav"

# Import private work reports, projects, signature and the v3 template into local data
[group('Data')]
expenses-import:
    uv run python tools/expense_import.py

# Open work expenses against local private data with the demo house on loopback
[group('Development')]
expenses-preview:
    @echo 'http://127.0.0.1:18179/#/casa/tools/gastos'
    cd atalaya && ATALAYA_HOST=127.0.0.1 ATALAYA_DEMO=1 ATALAYA_PORT=18179 uv run python -m atalaya_server

# Install the verified, local vision models used by Nutrition
[group('Setup')]
nutrition-model:
    @test -s atalaya/pose/pose.task && test -s atalaya/pose/pose-lite.task && test -s atalaya/pose/objects.tflite || uv run python atalaya/install_pose.py

# Prepare or update the private GPU worker on Aitor-PC (Ubuntu WSL, uv and NVIDIA)
[group('Setup')]
nutrition-gpu-setup:
    ssh aitor-pc 'mkdir -p -m 700 ~/atalaya-vision'
    scp tools/vision/worker.py tools/vision/setup.sh aitor-pc:atalaya-vision/
    ssh aitor-pc 'cd ~/atalaya-vision && bash setup.sh'

# Install verified SAM 3.1 and SAM 3D Body models from ModelScope on a provisioned worker
[group('Setup')]
nutrition-gpu-advanced:
    scp tools/vision/worker.py tools/vision/advanced.py tools/vision/advanced.sha256 tools/vision/download.sh tools/vision/local_dino.py aitor-pc:atalaya-vision/
    ssh aitor-pc 'cd ~/atalaya-vision && bash download.sh'

# Add the DA3 Giant 1.1 multi-view model when the GPU has sufficient free memory
[group('Setup')]
nutrition-gpu-giant:
    scp tools/vision/giant.sh aitor-pc:atalaya-vision/
    ssh aitor-pc 'cd ~/atalaya-vision && bash giant.sh'

# Check the GPU with encrypted synthetic pictures, without opening the diary
[group('Checks')]
nutrition-gpu-check:
    scp atalaya/pc_agent/atalaya_pc/vision.py aitor-pc:atalaya-vision/vision_bridge.py
    PYTHONPATH=atalaya uv run python tools/vision/check.py

# Preview Nutrition with fictional data, local only
[group('Development')]
nutrition-preview port="18183": nutrition-model
    @printf '%s\n' 'http://127.0.0.1:{{port}}/#/casa/tools/nutrition'
    cd atalaya && ATALAYA_HOST=127.0.0.1 ATALAYA_DEMO=1 ATALAYA_PORT={{quote(port)}} uv run python -m atalaya_server

# Judge the weight models on invented people, next to the previous ones (just nutrition-benchmark 200)
[group('Checks')]
nutrition-benchmark people="60":
    PYTHONPATH=tools/nutrition_lab:atalaya uv run python tools/nutrition_lab/judge.py --people {{people}}

# Judge the weight forecasts on real people (PMData, downloaded each time), and the invented ones against them
[group('Checks')]
nutrition-real:
    PYTHONPATH=tools/nutrition_lab:atalaya uv run python tools/nutrition_lab/real.py

# Hide days of two NIH trials where all the food was weighed, and see how well the app guesses them
[group('Data')]
nutrition-fed:
    PYTHONPATH=tools/nutrition_lab:atalaya uv run --with pandas python tools/nutrition_lab/fed.py

# Train the weight models again in GitHub Actions, on invented people only
[group('Data')]
nutrition-train people="2000":
    gh workflow run nutrition-lab.yml -f people={{people}}
    @echo "Follow it with 'gh run watch'. Then: gh run download RUN -n weight -D atalaya/atalaya_server/nutrition"

# Create the Food photo iPhone shortcut for an Atalaya origin (signed on macOS)
[group('Data')]
nutrition-shortcut address:
    uv run python tools/siri_shortcut.py --camera {{quote(address)}}

# Refresh the local food index from a USDA SR Legacy CSV archive
[group('Data')]
nutrition-index archive:
    uv run python tools/nutrition_foods.py {{quote(archive)}}

# Run the app using the configured home
[group('Development')]
run: dev

# Build the Home Assistant app
[group('Home Assistant app')]
build: image

# Preview the private Settle Up statement alongside the demo household on loopback
[group('Development')]
housing-preview:
    @echo 'http://127.0.0.1:18180/#/compra/gastos/hipoteca'
    cd atalaya && ATALAYA_HOST=127.0.0.1 ATALAYA_DEMO=1 ATALAYA_PORT=18180 uv run python -m atalaya_server
