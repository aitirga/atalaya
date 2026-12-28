"""Steam on this PC: its games, the one running, starting one and closing it, Big Picture.

Everything is read from Steam's own files and keys, with no account or key of Valve's:

- where Steam is, the game running now (RunningAppID) and Steam's process, from the registry
  (HKCU\\Software\\Valve\\Steam);
- the libraries (steamapps/libraryfolders.vdf) and in each one the games installed, one
  appmanifest_<id>.acf each: name, folder, size, when it was last played;
- the hours played, from the signed-in account's localconfig.vdf;
- each game's cover, from the pictures the Steam client keeps (appcache/librarycache).

Steam is driven through its own links (steam://rungameid/<id>, steam://open/bigpicture), opened by
Windows' shell (explorer), so a Steam started from here belongs to the shell and not to this program:
the scheduled task closes what this program started when it stops, and it would take Steam and its game
along. A game is closed as a person would: its windows are asked to close, and what is still running
from its folder a while later is ended.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from .steam_catalog import catalog

log = logging.getLogger("atalaya-pc")

# Not games: the runtimes, redistributables and tools Steam installs as apps.
NOT_GAMES = frozenset({228980, 1070560, 1391110, 1628350, 250820, 1493710, 2180100, 1826330})
NOT_GAME_NAME = re.compile(
    r"redistributable|steamworks|^proton\b|steam linux runtime|dedicated server|\bsdk\b|^steamvr\b|soundtrack", re.I
)
FULLY_INSTALLED = 4  # StateFlags: the game is all there
UPDATE_REQUIRED = 2
MAX_COVER = 700_000  # bytes: a cover bigger than this is not sent
CLOSE_SECONDS = 10.0  # a game asked to close gets this long before what is left of it is ended
# Its console_log.txt: «GameAction [AppID 620, ActionID 5] : LaunchApp waiting for user response to …»
_LAUNCH = re.compile(r"GameAction \[AppID (\d+), ActionID \d+\] : LaunchApp ([^\r\n]*)")
_ASKS = re.compile(r"waiting for user response to (\w+)")
_STARTED = ("changed task to CreatingProcess", "changed task to Completed", "changed task to Failed")
ACTIONS = frozenset({"launch", "bigpicture", "close_bigpicture", "quit_game", "start", "shutdown"})
BIG_PICTURE = re.compile(r"\bbig\s*picture\b", re.I)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# A second Atalaya library entry, never a Steam app to start or query. Both share playtime.
MONSTER_TRAIN = 2742830
MONSTER_TRAIN_MODS = MONSTER_TRAIN | (1 << 31)


def _has_mods(folder: str) -> bool:
    root = Path(folder)
    try:
        config = (root / "doorstop_config.ini").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return False
    return bool(re.search(r"(?im)^\s*enabled\s*=\s*false\s*$", config)) and all(
        (root / file).is_file()
        for file in ("winhttp.dll", "BepInEx/core/BepInEx.Preloader.dll", "BepInEx/plugins/DivineWar/DivineWar.dll")
    )


# --- Valve's text format (VDF / ACF) ----------------------------------------------------------------

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|(//[^\n]*)|([^\s{}"]+)')


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), text)


def parse_vdf(text: str) -> dict[str, Any]:
    """Valve's nested «"key" "value"» / «"key" { ... }» text as dictionaries (keys kept as written)."""
    stack: list[dict[str, Any]] = [{}]
    key: str | None = None
    for match in _TOKEN.finditer(text):
        quoted, brace, comment, bare = match.groups()
        if comment is not None:
            continue
        if brace == "{":
            child: dict[str, Any] = {}
            if key is not None:
                stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            token = _unescape(quoted) if quoted is not None else bare
            if quoted is None and token.startswith("[$"):  # a platform condition after a value
                continue
            if key is None:
                key = token
            else:
                stack[-1][key] = token
                key = None
    return stack[0]


def pick(node: Any, *names: str) -> Any:
    """node[name][name]..., matching keys whatever their case (Steam writes «apps» and «Apps»)."""
    for name in names:
        if not isinstance(node, dict):
            return None
        wanted = name.lower()
        node = next((value for key, value in node.items() if key.lower() == wanted), None)
    return node


def _int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _read_vdf(path: Path) -> dict[str, Any]:
    try:
        return parse_vdf(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


# --- the games ------------------------------------------------------------------------------------


@dataclass
class Game:
    appid: int
    name: str
    folder: str  # where it is installed
    size: int = 0  # bytes on disk
    last_played: int = 0  # Unix time, 0 when never
    playtime: int = 0  # minutes played
    installed: bool = True  # all there (not downloading or half-installed)

    installable: bool = False
    downloading: bool = False
    seen: int = 0  # first local cover, not an account purchase timestamp

    def said(self) -> dict[str, Any]:
        """What Atalaya is told: everything but where it lives on this PC."""
        found = asdict(self)
        del found["folder"]
        if self.appid == MONSTER_TRAIN_MODS:
            found["base_appid"] = MONSTER_TRAIN
        return found


def is_game(appid: int, name: str) -> bool:
    return appid not in NOT_GAMES and not NOT_GAME_NAME.search(name)


def libraries(root: Path) -> list[Path]:
    """Steam's library folders: its own and the ones in libraryfolders.vdf, each once."""
    found = [root]
    folders = pick(_read_vdf(root / "steamapps" / "libraryfolders.vdf"), "libraryfolders") or {}
    for entry in folders.values() if isinstance(folders, dict) else []:
        path = pick(entry, "path") if isinstance(entry, dict) else entry
        if isinstance(path, str) and path:
            found.append(Path(path))
    unique: list[Path] = []
    for path in found:
        if not any(str(path).lower().rstrip("\\/") == str(seen).lower().rstrip("\\/") for seen in unique):
            unique.append(path)
    return unique


def installed_games(root: Path) -> list[Game]:
    games: dict[int, Game] = {}
    for library in libraries(root):
        apps = library / "steamapps"
        try:
            manifests = sorted(apps.glob("appmanifest_*.acf"))
        except OSError:
            continue
        for manifest in manifests:
            state = pick(_read_vdf(manifest), "AppState")
            if not isinstance(state, dict):
                continue
            appid, name = _int(pick(state, "appid")), str(pick(state, "name") or "").strip()
            if not appid or not name or not is_game(appid, name) or appid in games:
                continue
            flags = _int(pick(state, "StateFlags"))
            folder = apps / "common" / str(pick(state, "installdir") or "")
            games[appid] = Game(
                appid,
                name,
                str(folder),
                size=_int(pick(state, "SizeOnDisk")),
                last_played=_int(pick(state, "LastPlayed")),
                installed=bool(flags & FULLY_INSTALLED),
                downloading=bool(flags & (512 | 1024 | 1048576 | 2097152 | 4194304))
                and not bool(flags & FULLY_INSTALLED),
            )
    return list(games.values())


def account_folder(root: Path, user: int | None) -> Path | None:
    """The signed-in account's userdata folder, or the one used last."""
    userdata = root / "userdata"
    if user:
        mine = userdata / str(user)
        if mine.is_dir():
            return mine
    try:
        folders = [path for path in userdata.iterdir() if path.is_dir() and path.name.isdigit() and path.name != "0"]
    except OSError:
        return None
    return max(folders, key=lambda path: path.stat().st_mtime, default=None)


def played(root: Path, user: int | None) -> dict[int, tuple[int, int]]:
    """appid -> (last played, minutes played), from the account's localconfig.vdf."""
    folder = account_folder(root, user)
    if folder is None:
        return {}
    config = _read_vdf(folder / "config" / "localconfig.vdf")
    apps = pick(config, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps") or {}
    found = {}
    for key, value in apps.items() if isinstance(apps, dict) else []:
        if key.isdigit() and isinstance(value, dict):
            found[int(key)] = (_int(pick(value, "LastPlayed")), _int(pick(value, "Playtime")))
    return found


# The pictures the client keeps, by name: «library_600x900» (and the newer «library_capsule») is the tall
# cover, «header» the wide one. Newer clients keep them in folders named after a hash, older ones flat.
TALL_COVER = re.compile(r"library_600x900|library_capsule", re.I)
WIDE_COVER = re.compile(r"^header", re.I)
PICTURES = frozenset({".jpg", ".jpeg", ".png"})


def cover_file(root: Path, appid: int, wide: bool = False) -> Path | None:
    """The cover the Steam client shows for a game: the tall one (600×900), or its wide header."""
    cache = root / "appcache" / "librarycache"
    pattern = WIDE_COVER if wide else TALL_COVER
    found: list[Path] = []
    with contextlib.suppress(OSError):
        found += [path for path in cache.glob(f"{appid}_*") if pattern.search(path.name.split("_", 1)[1])]
    with contextlib.suppress(OSError):
        found += [path for path in (cache / str(appid)).rglob("*") if pattern.search(path.name)]
    found = [path for path in found if path.suffix.lower() in PICTURES and path.is_file()]

    def rank(path: Path) -> tuple[bool, int]:
        with contextlib.suppress(OSError):
            return ("600x900" in path.name or wide, path.stat().st_size)
        return (False, 0)

    return max(found, key=rank, default=None)


# --- Windows ----------------------------------------------------------------------------------------


class System(Protocol):
    """What this module needs from Windows; a fake one in the tests."""

    def root(self) -> Path | None: ...  # where Steam is installed
    def exe(self) -> Path | None: ...
    def running_app(self) -> int: ...  # the game Steam says is running, 0 when none
    def steam_pid(self) -> int: ...  # Steam's own process, 0 when it is not running
    def user(self) -> int | None: ...  # the signed-in account (its 32-bit id)
    def alive(self, pid: int) -> bool: ...
    def open_link(self, link: str) -> None: ...
    def run(self, args: list[str]) -> None: ...
    def processes_in(self, folder: str) -> list[int]: ...  # what is running from inside a folder
    def ask_to_close(self, pids: set[int]) -> int: ...  # WM_CLOSE to their windows; how many
    def end(self, pid: int) -> None: ...


def _confirm_install(name: str) -> None:
    """A missing, ambiguous or different Steam dialog must be left to the user."""
    try:
        script = Path(__file__).with_name("install.ps1").read_text(encoding="utf-8")
        powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run(  # noqa: S603 - fixed packaged script, the title is only data
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "ATALAYA_GAME_TITLE": name},
            creationflags=_NO_WINDOW,
            timeout=14,
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        log.info("Steam may need manual installation confirmation")


class Steam:
    def __init__(self, system: System | None) -> None:
        self.system = system
        self.names: dict[int, str] = {}  # appid -> name, from the last time the games were read
        self.folders: dict[int, str] = {}
        self._closing: dict[int, float] = {}  # appid -> when it was asked to close
        self._looked: set[int] = set()  # running apps looked for among the games once (a tool is not one)

    @property
    def root(self) -> Path | None:
        return self.system.root() if self.system else None

    def games(self) -> list[Game]:
        """The local Steam library, the ones played last first, with the hours played."""
        root = self.root
        if root is None:
            return []
        found = installed_games(root)
        user = self.system.user() if self.system else None
        times = played(root, user)
        products = catalog(root) if user else {}
        known = {game.appid for game in found}
        for appid, name in products.items():
            if appid not in known and is_game(appid, name):
                found.append(Game(appid, name, "", installed=False))
        for game in found:
            game.installable = not game.installed and game.appid in products
            with contextlib.suppress(OSError):
                info = (root / "appcache" / "librarycache" / str(game.appid)).stat()
                game.seen = int(getattr(info, "st_birthtime", info.st_ctime))
        for game in found:
            last, minutes = times.get(game.appid, (0, 0))
            game.last_played, game.playtime = max(game.last_played, last), minutes
        base = next((game for game in found if game.appid == MONSTER_TRAIN and game.installed), None)
        if base and _has_mods(base.folder) and not any(g.appid == MONSTER_TRAIN_MODS for g in found):
            found.append(replace(base, appid=MONSTER_TRAIN_MODS, name=f"{base.name} - Mods"))
        found.sort(key=lambda game: (-game.last_played, game.name.lower()))
        self.names = {game.appid: game.name for game in found if game.installed}
        self.folders = {game.appid: game.folder for game in found if game.installed}
        return found

    def install(self, appid: int) -> dict[str, bool]:
        """Only request one known game. Steam chooses its library and checks the account and space."""
        system = self.require()
        game = next((game for game in self.games() if game.appid == appid), None)
        if not game or appid >= 2**31 or not (game.installed or game.installable):
            raise ValueError("No encuentro ese juego en la biblioteca de Steam del PC")
        if game.installed or game.downloading:
            return {"installed": game.installed, "downloading": game.downloading}
        system.open_link(f"steam://install/{appid}")
        if sys.platform == "win32" and isinstance(system, WinSystem):
            _confirm_install(game.name)
        return {"installed": False, "downloading": False}

    def running_app(self) -> int:
        """Steam uses the same ID for both launches. Check its process log even after an agent restart."""
        appid = self.system.running_app() if self.system else 0
        if appid != MONSTER_TRAIN or not (root := self.root):
            return appid
        try:
            with (root / "logs/gameprocess_log.txt").open("rb") as stream:
                stream.seek(max(0, stream.seek(0, os.SEEK_END) - 65536))
                lines = stream.read().splitlines()
        except OSError:
            return appid
        for line in reversed(lines):
            if f"Remove {MONSTER_TRAIN} from running list".encode() in line:
                break
            if f"AppID {MONSTER_TRAIN} adding PID ".encode() in line and b"monstertrain2.exe" in line.lower():
                return MONSTER_TRAIN_MODS if b"--doorstop-enabled true" in line else appid
        return appid

    def status(self, titles: list[str] = ()) -> dict[str, Any] | None:
        """Whether Steam is there and running, the game running (its id and name) and Big Picture on screen."""
        if self.system is None or self.root is None:
            return None
        pid = self.system.steam_pid()
        running = bool(pid) and self.system.alive(pid)
        game = self.running_app() if running else 0
        if game and game not in self.names and game not in self._looked:
            self._looked.add(game)
            with contextlib.suppress(OSError, ValueError):
                self.games()
        return {
            "running": running,
            "game": game or None,
            "name": self.names.get(game) if game else None,
            "closing": bool(game and time.monotonic() - self._closing.get(game, -1e9) < CLOSE_SECONDS * 2),
            "bigpicture": running and any(BIG_PICTURE.search(title) for title in titles),
        }

    def cover(self, appid: int, wide: bool = False) -> str | None:
        """The game's cover from Steam's own pictures, as base64 (None when it has none)."""
        root = self.root
        path = cover_file(root, appid, wide) if root else None
        if path is None:
            return None
        try:
            data = path.read_bytes()
        except OSError:
            return None
        return base64.b64encode(data).decode() if 0 < len(data) <= MAX_COVER else None

    def require(self) -> System:
        if self.system is None or self.root is None:
            raise OSError("Steam is not installed on this PC")
        return self.system

    def launch(self, appid: int) -> dict[str, Any]:
        system = self.require()
        self.games()
        if appid not in self.names:
            raise ValueError("that game is not installed on this PC")
        variants = (MONSTER_TRAIN, MONSTER_TRAIN_MODS)
        if appid in variants and (pid := system.steam_pid()) and system.alive(pid):
            running = self.running_app()
            if running in variants and running != appid:
                raise ValueError("Close Monster Train 2 before switching between the original and mods")
        if appid == MONSTER_TRAIN_MODS:
            exe = system.exe()
            if not exe:
                raise OSError("Steam executable not found")
            system.run([str(exe), "-applaunch", str(MONSTER_TRAIN), "--doorstop-enabled", "true"])
        else:
            system.open_link(f"steam://rungameid/{appid}")
        log.info("started %s (%d) in Steam", self.names[appid], appid)
        return {"launched": appid, "name": self.names[appid]}

    def _console(self) -> Path | None:
        return self.root / "logs" / "console_log.txt" if self.root else None

    def mark(self) -> int:
        """Where Steam's log ends now, to read from there how a launch goes."""
        try:
            return self._console().stat().st_size
        except (OSError, AttributeError):
            return 0

    def launch_step(self, appid: int, mark: int) -> tuple[str, str | None]:
        """How far Steam has got with a game since `mark`: (\"done\" | \"going\" | \"asks\", what it asks)."""
        try:
            path = self._console()
            with path.open("rb") as handle:
                handle.seek(mark if path.stat().st_size >= mark else 0)
                said = handle.read().decode("utf-8", "replace")
        except (OSError, AttributeError):  # a Steam that keeps no log: nothing to follow
            return "done", None
        if appid == MONSTER_TRAIN_MODS:
            appid = MONSTER_TRAIN
        steps = [found[2].strip() for found in _LAUNCH.finditer(said) if int(found[1]) == appid]
        if any(step.startswith(_STARTED) for step in steps):
            return "done", None
        asked = _ASKS.match(steps[-1]) if steps else None
        return ("asks", asked[1]) if asked else ("going", None)

    def own_pids(self) -> set[int]:
        """Steam's programs, without the games inside its folder."""
        if self.system is None or self.root is None:
            return set()
        games = set(self.system.processes_in(str(self.root / "steamapps")))
        return set(self.system.processes_in(str(self.root))) - games

    def big_picture(self, on: bool) -> dict[str, Any]:
        self.require().open_link("steam://open/bigpicture" if on else "steam://close/bigpicture")
        return {"bigpicture": on}

    def start(self) -> dict[str, Any]:
        self.require().open_link("steam://open/games")
        return {"started": True}

    def shutdown(self) -> dict[str, Any]:
        system = self.require()
        exe = system.exe()
        if exe is None:
            raise OSError("Steam's program is not where the registry says")
        system.run([str(exe), "-shutdown"])
        return {"shutdown": True}

    async def quit_game(self, wait: float = CLOSE_SECONDS) -> dict[str, Any]:
        """Close the game running: its windows asked to close, and after `wait` what is left of it ended."""
        import asyncio

        system = self.require()
        appid = self.running_app()
        if not appid:
            return {"closed": None}
        if appid not in self.folders:
            self.games()
        folder = self.folders.get(appid)
        if not folder:
            raise OSError("cannot tell which programs are that game's")
        pids = set(system.processes_in(folder))
        if not pids:
            return {"closed": appid, "ended": 0}
        self._closing[appid] = time.monotonic()
        asked = system.ask_to_close(pids)
        log.info("asked %s (%d) to close: %d windows", self.names.get(appid, appid), appid, asked)
        end = time.monotonic() + wait
        while time.monotonic() < end and any(system.alive(pid) for pid in pids):
            await asyncio.sleep(0.5)
        left = [pid for pid in system.processes_in(folder) if system.alive(pid)]
        for pid in left:
            with contextlib.suppress(OSError):
                system.end(pid)
        if left:
            log.info("ended %d programs of %d that did not close", len(left), appid)
        return {"closed": appid, "ended": len(left)}


if sys.platform == "win32":
    import ctypes
    import winreg
    from ctypes import wintypes

    from .procs import images

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _QUERY = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    _TERMINATE = 0x0001
    _STILL_ACTIVE = 259
    _WM_CLOSE = 0x0010
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _kernel32.OpenProcess.restype = wintypes.HANDLE

    def _value(path: str, name: str, hive: int = winreg.HKEY_CURRENT_USER) -> Any:
        try:
            with winreg.OpenKey(hive, path) as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    class WinSystem:
        def root(self) -> Path | None:
            for value in (
                _value(r"Software\Valve\Steam", "SteamPath"),
                _value(r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath", winreg.HKEY_LOCAL_MACHINE),
            ):
                if isinstance(value, str) and value and Path(value).is_dir():
                    return Path(value)
            return None

        def exe(self) -> Path | None:
            value = _value(r"Software\Valve\Steam", "SteamExe")
            if isinstance(value, str) and Path(value).is_file():
                return Path(value)
            root = self.root()
            return root / "steam.exe" if root and (root / "steam.exe").is_file() else None

        def running_app(self) -> int:
            return _int(_value(r"Software\Valve\Steam", "RunningAppID"))

        def steam_pid(self) -> int:
            return _int(_value(r"Software\Valve\Steam\ActiveProcess", "pid"))

        def user(self) -> int | None:
            return _int(_value(r"Software\Valve\Steam\ActiveProcess", "ActiveUser")) or None

        def alive(self, pid: int) -> bool:
            handle = _kernel32.OpenProcess(_QUERY, False, pid)
            if not handle:
                return False
            try:
                code = wintypes.DWORD()
                return bool(_kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == _STILL_ACTIVE
            finally:
                _kernel32.CloseHandle(handle)

        def open_link(self, link: str) -> None:
            # Through the shell: what starts belongs to it, not to this program's job.
            subprocess.Popen(["explorer.exe", link], creationflags=_NO_WINDOW, close_fds=True)  # noqa: S603, S607

        def run(self, args: list[str]) -> None:
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(args, creationflags=flags, close_fds=True)  # noqa: S603 - Steam, fixed arguments

        def processes_in(self, folder: str) -> list[int]:
            inside = os.path.normcase(os.path.abspath(folder)).rstrip("\\") + "\\"
            return [pid for pid, path in images().items() if os.path.normcase(path).startswith(inside)]

        def ask_to_close(self, pids: set[int]) -> int:
            windows: list[int] = []

            def collect(hwnd: int, _lparam: int) -> bool:
                pid = wintypes.DWORD()
                _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in pids and _user32.IsWindowVisible(hwnd):
                    windows.append(hwnd)
                return True

            _user32.EnumWindows(_ENUM(collect), 0)
            for hwnd in windows:
                _user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
            return len(windows)

        def end(self, pid: int) -> None:
            handle = _kernel32.OpenProcess(_TERMINATE, False, pid)
            if not handle:
                raise OSError(f"cannot end process {pid}")
            try:
                _kernel32.TerminateProcess(handle, 1)
            finally:
                _kernel32.CloseHandle(handle)

    def system() -> System | None:
        return WinSystem()

else:

    def system() -> System | None:
        return None
