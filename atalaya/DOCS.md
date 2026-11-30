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

## Options

- `language`: `auto` (Home Assistant's language, then the browser's), `es` or
  `en`. Each visitor can still switch it in Settings (the button in the corner).
- `allowed_hosts`: extra host names to answer to.
