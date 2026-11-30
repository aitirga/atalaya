# Atalaya

A home dashboard for this Home Assistant: the weather, your scenes, and a tile
per area with its lights, climate and blinds.

## Use

Start the app and open `http://homeassistant.local:8099`, or this machine's IP
address on port 8099. There is nothing to set up: it shows the areas defined in
Home Assistant and the devices assigned to them. A device with no area appears
under "No area"; hidden entities are not shown.

## Access

Atalaya has no login. Anyone who can reach port 8099 can see the house and
control lights, switches, climate, covers, scripts, scenes and automations.
Locks and alarm panels are never controllable from it.

With the Tailscale app installed and signed in, the same page is reachable from
any device on your tailnet: `http://homeassistant:8099` with MagicDNS.

Atalaya only answers to IP addresses, `.local`, `.lan`, `.home.arpa` and
`.ts.net` names and single-word host names. To reach it by another name, add the
name to `allowed_hosts`.

## People

The top of the home view says whether you are detected at home or away. Since
there is no login, Atalaya recognises you by the device you open it with:

- a phone Home Assistant already follows for you through the router (the device
  trackers listed in your person) is recognised on the home Wi-Fi by itself;
- any other device (a laptop, or a phone that comes in over Tailscale) is tied
  to a person with the `people_devices` option.

Everybody sees their own status only. The person linked to Home Assistant's
owner account also sees where the others are. A device that belongs to nobody
sees no one, and the presence of other people is not sent to its browser at
all. Settings shows who this device was recognised as, and its address when it
was not.

## Options

- `language`: `auto` (Home Assistant's language, then the browser's), `es` or
  `en`. Each visitor can still switch it in Settings (the button in the corner).
- `allowed_hosts`: extra host names to answer to.
- `room_groups`: areas that are really one space, shown as a single wide block
  with their lights controllable right on it. One entry per block, the areas'
  names (or ids) joined with `+`, for example `Sala de estar + Cocina`.
- `people_devices`: devices that belong to a person, besides the phones Home
  Assistant follows. `person` is the person's entity (`ana` or
  `person.ana`) and `device` an IP address (for example the device's tailnet
  address) or a MAC address (a computer on the home network).
