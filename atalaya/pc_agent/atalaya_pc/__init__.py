"""atalaya-pc: lets Atalaya drive a Windows PC on the TV (see README.md)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("atalaya-pc")
except PackageNotFoundError:  # run from the source tree
    __version__ = "0.0.0"
