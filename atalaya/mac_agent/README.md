# atalaya-mac

The small program that lets Atalaya put a video, or a game of the Windows PC, on a Mac's screen, whatever
device it is asked from.

It starts by itself when you sign in to the Mac (a LaunchAgent, `com.aitirga.atalaya-mac`), opens one WebSocket to
Atalaya and follows only these orders:

- **open**: Moonlight, or Moonlight Enhanced, streaming the PC, with the picture Atalaya chose for the network. It
  is opened with its command line, so what is set in its preferences is not changed. The picture is one of a few
  known ones, and the PC one it is already paired with. When the one asked for shows no picture in 25 s, the
  other one opens instead.
- **close**: that Moonlight, and no other.
- **free**: room for a game, asked only with Atalaya's «Force» or «Reconnect»: closes every Moonlight that plays on
  this Mac and tells the PC to put out whoever is connected from any other device, as Moonlight's own «Quit» does. It
  uses the pairing Moonlight or Enhanced keeps here, and checks that the PC is the one they paired with.
- **video**: a web link in a Chrome of its own at full screen, and its remote: pause, jumps, speed, the Mac's
  volume, without spoilers or as it is, and closing it.
- **probe**: how far home is (the time a connection to Atalaya takes), to choose the picture.

## Videos

A link opens in Google Chrome with a profile of its own (`~/Library/Application Support/atalaya-mac/chrome`), so your
everyday Chrome, its tabs and its sessions are not touched. It comes to the front at full screen and plays in the
best quality; YouTube's cookie notice is answered with «Reject all». Closing it gives the front back to the app that
had it. Chrome goes on playing if this program is updated or restarted.

Without spoilers only the video is seen, and the Mac's keyboard drives it: space, the arrows (10 s, or 30 s with
Shift), M to mute and Esc to close. With the site's own player on screen, the site's keys work.

To watch without ads with Premium, press «Sign in» in Atalaya's PC settings, under the Mac: YouTube's sign-in
opens in that Chrome, once. A video is not opened over a game, a Mac that sleeps cannot be woken from here, and on a
locked one the video waits behind the password (Atalaya says so).

`atalaya_mac/chrome.py`, which drives the page, is the PC agent's file: a link to it, sent whole in the package.
When it changes, bump the version in `pyproject.toml` and put its new hash there (a test checks it).

## Games

If the PC is also reached from outside home, add it in Moonlight by its Tailscale address (`100.…`) and not by
its short name: Moonlight tries its addresses one by one, and a name the Mac cannot resolve costs it 7 s each time.

While Moonlight streams, Apple's peer-to-peer Wi-Fi (AWDL: AirDrop, Sidecar) is kept off, because it makes the
Wi-Fi jump between channels and the picture stutter. It needs `sudo` to run `ifconfig awdl0 down` and `up`
without a password; without that, or with `moonlight_awdl_disabler` running, it is left alone. It goes back on
when Moonlight closes, also after a crash of this program.

## Moonlight Enhanced

The official Moonlight Enhanced takes no orders, so this program builds its own from the public source
(`atalaya_mac/recipe`): `launch.patch` adds the options to open straight into a PC, closes it when the stream
ends, shows the enlarged frames at a steady pace instead of as they come, keeps AWDL off for as long as the
stream lasts (macOS turns it on again after some seconds), and gives a busy PC time to answer instead of taking
it for one that is not paired. `atalaya-mac enhanced` builds the newest release and puts it in `/Applications`;
it needs Xcode with its Metal toolchain, `meson`, `ninja` and `nasm`. Pair it with the PC by hand, once, and
choose in its settings **Metal** as the renderer, **MetalFX** and *smoothness*.

From then on a new release is looked for once a day and taken three days after it comes out. It is built while
nothing is played and the Mac is plugged in. The one before is kept, and comes back if the new one shows no picture
the first time; that release is not tried again, and Atalaya's settings say so. What the last build said is in
`~/Library/Application Support/atalaya-mac/enhanced/build.log`.

## Looking into it

`atalaya-mac status` says whether it is paired. Its log is `~/Library/Logs/atalaya-mac.log`; what
Moonlight says of each game, with the frames it lost, is in `/tmp/Moonlight-*.log`, and what Enhanced does in
`~/Library/Logs/Moonlight/`.
