# atalaya-mac

The small program that lets Atalaya open a game of the Windows PC on a Mac, whatever device it is asked from.

It runs in the signed-in user's session (a LaunchAgent, `com.aitirga.atalaya-mac`), opens one WebSocket to
Atalaya and follows only these orders:

- **open**: Moonlight streaming the PC, with the picture Atalaya chose for the network. It is opened with
  Moonlight's own command line, so what is set in Moonlight's preferences is not changed. The picture is one
  of a few known ones, and the PC one that Moonlight is already paired with.
- **close**: that Moonlight, and no other.
- **probe**: how far home is (the time a connection to Atalaya takes), to choose the picture.

If the PC is also reached from outside home, add it in Moonlight by its Tailscale address (`100.…`) and not by
its short name: Moonlight tries its addresses one by one, and a name the Mac cannot resolve costs it 7 s each time.

While Moonlight streams, Apple's peer-to-peer Wi-Fi (AWDL: AirDrop, Sidecar) is kept off, because it makes the
Wi-Fi jump between channels and the picture stutter. It needs `sudo` to run `ifconfig awdl0 down` and `up`
without a password; without that, or with `moonlight_awdl_disabler` running, it is left alone. It goes back on
when Moonlight closes, also after a crash of this program.

`atalaya-mac status` says whether it is paired. Its log is `~/Library/Logs/atalaya-mac.log`; what
Moonlight said of the last game, with the frames it lost, is in `atalaya-moonlight.log`, next to it.
