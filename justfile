set shell := ["bash", "-euo", "pipefail", "-c"]
set dotenv-load := true

# List the commands
default:
    @just --list

# Install the dependencies
[group('Setup')]
setup:
    uv sync
    @test -f .env || { cp .env.example .env && chmod 600 .env && echo "Created .env: add HA_URL and HA_TOKEN to use your own house."; }

# Run against the Home Assistant in .env (the demo house when it has no token) on :8099
[group('Development')]
dev:
    cd atalaya && uv run python -m atalaya_server

# Run the invented demo house on :8099, whatever .env says
[group('Development')]
demo:
    cd atalaya && ATALAYA_DEMO=1 uv run python -m atalaya_server

# Lint, check formatting and run the tests (Python's, and the page's with Node)
[group('Checks')]
check:
    uv run ruff check .
    uv run ruff format --check .
    uv run pytest -q
    node --test tests/js/*.test.mjs

# Format the Python code
[group('Checks')]
format:
    uv run ruff check --fix .
    uv run ruff format .

# Rebuild the list of new integrations from tools/build_catalog.py
[group('Data')]
catalog:
    uv run python tools/build_catalog.py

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

# Publish a version: GitHub runs the checks, then writes the version on main (just release 0.2.0 "What changed")
[group('Release')]
release version notes:
    @test -z "$(git status --porcelain)" || { echo "Commit or stash your changes first." >&2; exit 1; }
    @git fetch -q origin main
    @test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" || { echo "Push main first: the release is made from what is on GitHub." >&2; exit 1; }
    gh workflow run release.yml -f version={{quote(version)}} -f notes={{quote(notes)}}
    @sleep 6
    gh run watch "$(gh run list --workflow release.yml --limit 1 --json databaseId --jq '.[0].databaseId')" --exit-status --interval 10
    git pull -q --ff-only
    @echo "Released {{version}}. Home Assistant will offer the update; 'just deploy' installs it now."

# Make the Home Assistant in .env fetch and install the newest release now (same network, admin HA_TOKEN)
[group('Release')]
deploy:
    uv run python tools/deploy.py

# Show the last CI and release runs
[group('Release')]
runs:
    gh run list --limit 8
