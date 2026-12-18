# HomePods and Echo Studio in the living room

Atalaya sends one Spotify queue to a Music Assistant sync group. The two HomePods use AirPlay through the Sendspin bridge. The Echo Studio receives Bluetooth audio from a computer running a Sendspin player. Keep that computer awake and within Bluetooth range while listening.

## Set up the computer

1. Pair the Echo Studio with the computer as a Bluetooth audio output. Disconnect other Bluetooth sources from the Echo first.
2. Run `just echo-outputs` and copy the exact stereo output name. Run `just echo-bridge "Echo Studio"`, replacing the name if necessary. Leave the command running. It uses the host in HA_URL on port 8927. If Music Assistant runs elsewhere, set SENDSPIN_URL to its local WebSocket address, for example `ws://music.local:8927/sendspin`. No Home Assistant token is needed on this computer.
3. In Music Assistant, check that **Atalaya Echo Studio** is online. Complete pairing if prompted. In Home Assistant, check that its Music Assistant entity is `media_player.atalaya_echo_studio`.

## Create the group once

In Music Assistant, make both HomePods available through the Sendspin AirPlay bridge. Create a [Sendspin sync group](https://www.music-assistant.io/faq/groups/) named **Atalaya Trio** with the two individual HomePods and **Atalaya Echo Studio**. Keep the existing HomePods group for normal playback. Stop that group before switching. A universal group can have an audible echo in the same room.

Check that Home Assistant exposes the new Music Assistant group as `media_player.atalaya_trio`. Atalaya checks both entity IDs and their availability. Group membership is configured in Music Assistant.

## Listen and adjust

In **Casa › Tools › Spotify**, stop playback, turn on **HomePod + Echo Studio** and play at low volume. Check each speaker individually. Bluetooth latency can change after reconnecting. To adjust timing, stop playback, exit the bridge with Ctrl+C and restart with a correction in milliseconds, for example `just echo-bridge "Echo Studio" 30`. Compare short percussion sounds before and after the change. To return to the original output, stop playback and turn the switch off.

## Alternative to keeping a computer awake

If the Home Assistant host has Bluetooth audio support and good reception in the living room, try the [Sendspin Bluetooth Bridge add-on](https://trudenboy.github.io/sendspin-bt-bridge/installation/ha-addon/). Pair with only one bridge at a time. Use the same player and group entity IDs above. Check that the Echo actually plays and that the HomePods can join the same Sendspin group before calibrating.

## Measure at the listening position

Run `just echo-track` to create `.data/atalaya-sync.wav`. Play this file once through the Music Assistant sync group, with normalization and crossfade off. Keep the phone still at ear height. Record continuously from before playback until the end. Use individual volume controls only. Do not pause, seek or change group membership.

| Playback time | Audible output |
| --- | --- |
| 0–20 s | One HomePod only |
| 20–40 s | Echo Studio only |
| 40–60 s | Same HomePod only |

Switch during the silent gaps around 20 and 40 seconds. Confirm by ear that the intended speaker plays each part. The recording cannot identify the physical speaker. Repeat with the second HomePod. Restore the original volumes afterwards.

Run `just echo-measure "recording.m4a"`. The tool matches the pulses and compares the Echo's arrival with the average of both HomePod segments. Positive means the Echo arrived late. For Music Assistant's [static playback delay](https://www.music-assistant.io/player-support/sendspin/), increase the Echo value if late, decrease it if early. Adjust one setting at a time and verify the direction with a second recording. A zero reading with only one speaker playing throughout is meaningless. The tool expects offsets under 480 ms and a stable reference.

Repeat after ten minutes and a Bluetooth reconnect. Aim for differences below 10 ms at the seat, then listen to all three together. A changing offset calls for troubleshooting the connection before applying a fixed correction.
