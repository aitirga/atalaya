"""atalaya-mac: lets Atalaya open a PC's game on this Mac (see README.md)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("atalaya-mac")
except PackageNotFoundError:  # run from the source tree
    __version__ = "0.0.0"
