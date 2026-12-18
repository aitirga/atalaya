"""The bridge must never silently select the computer's default speakers."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from echo_bridge import output_index  # noqa: E402


def test_exact_stereo_destination_only():
    laptop = {"name": "Laptop Speakers", "max_output_channels": 2}
    echo = {"name": "Echo Studio", "max_output_channels": 2}
    mono = {"name": "Echo Studio", "max_output_channels": 1}
    assert output_index([laptop, mono, echo], "echo studio") == 2
    for devices in ([laptop], [mono], [echo, echo], [{**echo, "name": "Echo Studio 2"}]):
        with pytest.raises(ValueError):
            output_index(devices, "Echo Studio")
