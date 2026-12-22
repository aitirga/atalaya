# atalaya-mac

The small program that lets Atalaya open a game of the Windows PC on a Mac, whatever device it is asked from.

It runs in the signed-in user's session (a LaunchAgent, `com.aitirga.atalaya-mac`), opens one WebSocket to
Atalaya and follows only these orders:

- **open**: Moonlight, or Moonlight Enhanced, streaming the PC, with the picture Atalaya chose for the network. It
  is opened with its command line, so what is set in its preferences is not changed. The picture is one of a few
  known ones, and the PC one it is already paired with. When the one asked for shows no picture in 25 s, the
  other one opens instead.
- **close**: that Moonlight, and no other.
- **probe**: how far home is (the time a connection to Atalaya takes), to choose the picture.

If the PC is also reached from outside home, add it in Moonlight by its Tailscale address (`100.…`) and not by
its short name: Moonlight tries its addresses one by one, and a name the Mac cannot resolve costs it 7 s each time.

While Moonlight streams, Apple's peer-to-peer Wi-Fi (AWDL: AirDrop, Sidecar) is kept off, because it makes the
Wi-Fi jump between channels and the picture stutter. It needs `sudo` to run `ifconfig awdl0 down` and `up`
without a password; without that, or with `moonlight_awdl_disabler` running, it is left alone. It goes back on
when Moonlight closes, also after a crash of this program.

## Moonlight Enhanced

The official Moonlight Enhanced takes no orders, so this program builds its own from the public source
(`atalaya_mac/recipe`): `launch.patch` adds the options to open straight into a PC, closes it when the stream ends,
and shows the enlarged frames at a steady pace instead of as they come. `atalaya-mac enhanced` builds the newest
release and puts it in `/Applications`; it needs Xcode with its Metal toolchain, `meson`, `ninja` and `nasm`. Pair it
with the PC by hand, once, and choose in its settings **Metal** as the renderer, **MetalFX** and *smoothness*.

From then on a new release is looked for once a day and taken three days after it comes out. It is built while
nothing is played and the Mac is plugged in. The one before is kept, and comes back if the new one shows no picture
the first time; that release is not tried again, and Atalaya's settings say so. What the last build said is in
`~/Library/Application Support/atalaya-mac/enhanced/build.log`.

## Looking into it

`atalaya-mac status` says whether it is paired. Its log is `~/Library/Logs/atalaya-mac.log`; what
Moonlight says of each game, with the frames it lost, is in `/tmp/Moonlight-*.log`, and what Enhanced does in
`~/Library/Logs/Moonlight/`.
