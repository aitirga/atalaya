# atalaya-pc

The small program that lets Atalaya drive a Windows PC plugged into the TV.

It runs in the signed-in user's session (a scheduled task «Atalaya PC», at sign-in, restarted when
it stops) and opens one WebSocket to Atalaya, which sends it orders:

- **open** a link in Chrome, in a profile of its own (`%LOCALAPPDATA%\atalaya-pc\chrome`), at full
  screen, after putting away what was on screen;
- **media**: play/pause, mute, ±10 s and full screen on the video of the page (through Chrome's
  DevTools protocol on 127.0.0.1:9229, only on this PC);
- **shield**, **seek**, **speed** and **layer**: hide the site's controls and suggestions, jump
  through the broadcast, set the playback rate and show the requested standings or schedule (or
  the board the AI looked up: a table, results, a bracket by rounds);
- **snapshot**: a small JPEG of what the screen shows, without Atalaya's layer, for the AI to read
  the broadcast's own graphics when «Tabla» is pressed (it goes to Atalaya, and from there to OpenAI).
  The remote follows the video on the screen even on pages with other previews;
- **stash** and **restore**: minimise the windows on screen, remembering where each one was, its
  size, whether it was maximised, their order and which had the focus, and put them back;
- **audio** sets the Windows display output or the current Chrome/mpv video
  independently. The older **volume** command remains for cached clients.
- **keys**: volume, mute and the media keys of Windows.
- **games**, **game_cover** and **steam** (`steam.py`): the Steam games installed (from each library's
  `appmanifest_*.acf` and the account's `localconfig.vdf`: name, size, last played, hours played), a
  game's cover from the pictures the Steam client keeps, and Steam driven through its own links: a game
  started (`steam://rungameid/<id>`, after closing Chrome and mpv and putting the windows away), Big
  Picture opened or closed, the running game closed (its windows asked to close, then whatever still runs
  from its folder ended) and Steam started or shut down. The links are opened by Windows' shell, so a
  Steam started from here does not belong to this program's task. What it shows also says the game
  running (the registry's `RunningAppID`) and whether Big Picture is on screen.
  Monster Train 2 also appears as **Monster Train 2 - Mods** when Divine War and BepInEx are installed
  with Doorstop disabled by default. Both share the Steam cover and playtime. Only the second entry
  starts Steam with `-applaunch 2742830 --doorstop-enabled true`. Close the game before switching modes.
- **mac** (`mac_play.py`): a Steam game streamed to a Mac. `start` puts the windows away, leaves the PC's own
  monitor alone at the size and rate asked for, and starts the game (or keeps the one running). From there
  this program looks after it: Vibepollo's log says who is connected, the game waits two minutes for
  somebody who left, and at the end (the game closed, nobody back, or `close`) the game is closed and the
  displays, the windows and Lossless Scaling go back to how they were. It is written down, so a restart in
  the middle goes on with it, or puts all back. Meanwhile nothing else is opened on the screen, nor is this
  program updated. What it shows says the session and its time left. It asks for no administrator rights.
- **stream** (`stream.py`, no order of its own): somebody looks at the TV through Moonlight. The TV leaves HDR
  (before the game, when `launch` comes with `sdr`), and gets it back two minutes after the last one left and the
  game closed; windows on the other monitor come to the TV, each once. `launch` also answers `asks` when Steam
  waits for somebody before it starts the game (its `console_log.txt` says so).
- **sound** (`sound.py`, no order of its own): for whoever connects, Vibepollo makes its virtual speakers the
  output. While they are, what they play is copied to the TV's own output, so that the room hears it too. Not
  during a game played on a Mac alone.
- **usb** (`virtualhere.py`): the devices of a VirtualHere hub (controllers, keyboard), taken with the
  client's own command line (`vhui64.exe -t "LIST"`, `"USE,<address>"`) when anything is opened (a game
  before it starts) and kept: every 20 s any that dropped is taken again, unless someone else uses it.
  The client is started if closed (through the shell) and a hub it forgot is added back. Atalaya says
  whether to keep them and which ones to leave out, by name; what it shows says how they are. The client's window is
  hidden (`ShowWindow(SW_HIDE)`, it stays in the tray), and its `-t` commands run hidden.
- **display** reports Windows display power changes (on, dim, off). Selecting the PC requests
  display power once. The existing TV sleep setting also turns the TV off after a minute of
  sustained display sleep or loss of the PC signal on its known LG input. Changing sources or
  recovering the picture cancels this. A lost agent connection alone leaves the TV on.
- **idle** (in what it shows): whole minutes since the last key or mouse movement (`GetLastInputInfo`),
  for Atalaya to put the PC to sleep when nobody uses it.
- **sleep**: put the PC to sleep (Windows' own sleep, never hibernation, with wake events allowed): it
  answers, hangs up and sleeps, and dials Atalaya again once awake. Atalaya wakes it with
  Wake-on-LAN through Home Assistant. With what it shows it also says how it sleeps and whether its
  network cards can wake it (on a cable, allowed to wake the PC, waking on a magic packet), read
  once per connection (`power.py`).
- **upscale**: let Chrome have the NVIDIA card upscale its videos (RTX Video Super Resolution and
  RTX Video HDR) or not, with or without `--disable_vp_super_resolution --disable_vp_auto_hdr`: a twin
  Chrome (profile `chrome-2`, port 9230, and back) signed in with the cookies of the one on screen
  gets ready behind it without a sound, lines its video up and takes over without a cut;
  it reports the card, what the Chrome running does and the NVIDIA app's setting (read only).
  In mpv, `auto` prefers Balanced Sharp. The remote can also select `balanced_sharp`,
  `performance_sharp`, `balanced`, `performance`, `detail` or `temporal` individually.
  `vsr` uses D3D11 video processing. The agent reports the applied
  filter separately from the saved preference. See [the setup guide](../../docs/modo-mpv.md).

Install it from Atalaya (Casa › PC › Añadir el PC), which shows the one line to paste in PowerShell.
It installs [uv](https://docs.astral.sh/uv/) if missing, this package, pairs with a one-time code
and registers the task. Atalaya asks it to update itself when this folder's version changes.

Files: `%APPDATA%\atalaya-pc\config.json` (Atalaya's address and this PC's key),
`%LOCALAPPDATA%\atalaya-pc\agent.log` and `stash.json` (what was on screen).

### Optional two-monitor setup for Moonlight

On a Windows host with a TV and a second monitor, let the streaming host capture the
primary display. Leave its output ID empty and disable automatic display configuration
and virtual displays. This avoids a stale output ID creating a third screen.

The agent can restore the two physical displays if a saved layout overrides them. This is
opt-in on each PC. Under `%LOCALAPPDATA%\atalaya-pc\displays`, place the extracted
[DisplayConfig 6.1.0](https://www.powershellgallery.com/packages/DisplayConfig/6.1.0)
module in `DisplayConfig` and create `layout.json` with three distinct model codes.
For example, `{"primary":"AAA1234","secondary":"BBB2345","virtual":"CCC3456"}`.
Use the codes between the first two # characters in each monitor's DevicePath from
`Get-DisplayInfo`. Restart the agent to read the profile.

The agent checks the active outputs every five seconds while the display is awake.
It only disables the specified virtual output after both physical displays are active
and the TV is primary. Remove the profile and restart the agent to stop restoring the layout.

Run it by hand with `atalaya-pc run`; `atalaya-pc status` says whether it is paired.
To remove it: `Unregister-ScheduledTask "Atalaya PC"` and `uv tool uninstall atalaya-pc`.
