"""The app manifest, the version and the release tool agree with each other."""

import shutil
import sys
from pathlib import Path

import pytest
import yaml
from atalaya_server import __version__

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import bump_version  # noqa: E402


def test_the_manifest_is_installable():
    manifest = yaml.safe_load((ROOT / "atalaya" / "config.yaml").read_text())
    assert {"name", "version", "slug", "description", "arch"} <= set(manifest)
    assert manifest["slug"] == "atalaya"
    assert isinstance(manifest["version"], str), "quote the version so YAML keeps it a string"
    assert set(manifest["arch"]) == {"amd64", "aarch64"}
    assert manifest["homeassistant_api"] is True
    assert not manifest.get("ingress"), "Atalaya is a page of its own, not a panel in Home Assistant"
    assert manifest["host_network"] is True, "needed to answer over IPv6 and on the Tailscale interface"
    assert "[PORT:8099]" in manifest["webui"]
    assert "ATALAYA_PORT=8099" in (ROOT / "atalaya" / "Dockerfile").read_text()
    assert (
        set(manifest["options"])
        == set(manifest["schema"])
        == {
            "language",
            "allowed_hosts",
            "people_devices",
            "ask_location",
            "transit_eta",
            "room_groups",
            "openai_api_key",
            "ai_model",
            "voice_model",
            "voice",
            "energy_price",
            "appliance_power",
            "mcp_token",
            "https_port",
            "typesafe_api_key",
            "jev_model",
            "quick_model",
            "shopping_notify",
            "zigbee_guard",
            "zigbee_notify",
            "zigbee_power_switch",
            "robot_keeper",
            "robot_time",
            "robot_time_free",
            "robot_notify",
            "voice_notices",
            "cinema_mode",
            "alexa_remote",
            "alexa_series",
            "spotify_player",
            "spotify_moderators",
            "public_host",
            "public_webapps",
            "public_port",
            "public_http_port",
            "twitch_client_id",
            "twitch_client_secret",
            "pandascore_token",
            "esports_briefing",
            "esports_time",
            "esports_notify",
            "podimo_email",
            "podimo_password",
            "bills_mail_host",
            "bills_mail_user",
            "bills_mail_password",
            "bills_mail_folder",
            "datadis_user",
            "datadis_password",
        }
    )
    for name in ("podimo_password", "bills_mail_password", "datadis_password"):
        assert manifest["schema"][name].startswith("password"), "the password must not show in the UI"
    assert manifest["schema"]["openai_api_key"].startswith("password"), "the key must not show in the UI"
    assert manifest["schema"]["typesafe_api_key"].startswith("password"), "the key must not show in the UI"
    assert "ssl" in manifest["map"], "HTTPS for the microphone reads /ssl"
    assert "openssl" in (ROOT / "atalaya" / "Dockerfile").read_text()


def test_one_version_everywhere():
    assert __version__ == bump_version.current_version()
    assert f"## {__version__}\n" in (ROOT / "atalaya" / "CHANGELOG.md").read_text()
    assert yaml.safe_load((ROOT / "repository.yaml").read_text())["url"].endswith("/atalaya")


@pytest.fixture
def copy(tmp_path):
    (tmp_path / "atalaya").mkdir()
    for name in ("config.yaml", "CHANGELOG.md"):
        shutil.copy(ROOT / "atalaya" / name, tmp_path / "atalaya" / name)
    return tmp_path


def test_bump_writes_the_version_and_the_changelog(copy):
    before = bump_version.current_version(copy)
    bump_version.bump("9.0.0", "  Something\nnew  ", copy)
    assert bump_version.current_version(copy) == "9.0.0"
    assert yaml.safe_load((copy / "atalaya" / "config.yaml").read_text())["version"] == "9.0.0"
    changelog = (copy / "atalaya" / "CHANGELOG.md").read_text()
    assert changelog.startswith("# Changelog\n\n## 9.0.0\n\n- Something new\n\n")
    assert f"## {before}\n" in changelog


@pytest.mark.parametrize("version", ["0.0.1", "1.2", "v2.0.0", "2.0.0-beta", ""])
def test_bump_refuses_versions_that_are_not_newer(copy, version):
    with pytest.raises(ValueError):
        bump_version.bump(version, "notes", copy)


def test_bump_needs_notes(copy):
    with pytest.raises(ValueError):
        bump_version.bump("9.0.0", "   ", copy)
