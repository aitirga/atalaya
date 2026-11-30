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

# Lint, check formatting and run the tests
[group('Checks')]
check:
    uv run ruff check .
    uv run ruff format --check .
    uv run pytest -q

# Format the Python code
[group('Checks')]
format:
    uv run ruff check --fix .
    uv run ruff format .

# Rebuild the list of new integrations from tools/build_catalog.py
[group('Data')]
catalog:
    uv run python tools/build_catalog.py

# Build the Home Assistant app image locally, as the Supervisor would (docker or podman)
[group('Home Assistant app')]
image arch="amd64":
    $(command -v docker || command -v podman) build --platform linux/{{arch}} -t atalaya:dev atalaya

# Run that image as Home Assistant would, against the demo house, on :8099
[group('Home Assistant app')]
image-run: image
    $(command -v docker || command -v podman) run --rm -p 127.0.0.1:8099:8099 -e ATALAYA_DEMO=1 -e ATALAYA_HOST=0.0.0.0 atalaya:dev
