# Atalaya

A home dashboard that sits next to Home Assistant: the sky outside, a few scenes
and one tile per room that glows with the colour of its lights. Tap a room for
big, thumb-sized controls. It reads the house from Home Assistant at run time,
so there is nothing to configure and nothing about your home in this repository.

![The demo house](docs/screenshot.png)

## What it shows

| View | Contents |
| --- | --- |
| **Live** | The summary of the moment. A header that follows the sky with the temperature indoors and outside, today's forecast (tomorrow's in the evening) and who is home; Home Assistant's notifications as cards; what is going on right now, a strip each and only while it matters (the robot cleaning or needing somebody, an appliance running, the TV on, lights or heating left on with nobody home, a series with a new episode in the evening, the shopping list), each leading to its place; the scenes of this time of day; the rooms in use as tiles and the quiet ones as chips. A room opens in a sheet you drag on a phone, with a slider per light, whites and colours, the thermostat and the blinds (drawn as a window you pull up and down). |
| **Casa** | The house's own things in panels behind a glass switch at the top (holding the Casa tab lists them to jump to one), each only when the house has it: **Clima**, **TV** (the whole TV on a page, as its sheet has it, with the esports, the YouTube, Twitch and Kick channels each person follows (La Casa de los Gemelos on Kick, with the nights before) — live, next and past streams, where each video was left, AI summaries, stars and tastes — and Podimo podcasts) and **Tools**, a hub of tiles that glow while busy: **Spotify** (a shared music queue), **Robot** (the robot's page) and **Interfono** (the intercom with every room that has a speaker) open their page under it, with a way back, and the oven, the washer and every other appliance their sheet. The robot's notices count on the tab, and a green dot says a new episode is out. **Clima**: the house as a 3D model (when there is a floor plan); every room's temperature in one chart for a day or a week, stepping back through the days, with humidity below on demand and the heating behind as grey bars in tado's three strengths (from the owner's tado° account when it is linked); then a thermostat per climate device with its own chart of the same day. |
| **Spending** | What the house draws now and who draws it, today and this month so far and where they are heading, last month at the same point, the last 30 days, who uses the most, the hours the heating ran, the gas from the meter's readings (typed, or a photo the AI reads) day by day and adding up to the month's forecast, and the electricity, gas and water bills (PDFs or photos the AI sorts and reads, from a mailbox on their own, or typed): their prices with taxes and fixed charges replace the defaults, a model that compares them with what was measured finds the part of the house with no meter and forecasts the next ones with a range, and they are charted month by month and price by price. |
| **Shopping** | Two panels behind a glass switch at the top (holding the Compra tab opens either one directly). **List**: the family's shopping list, a card per aisle with round ticks. Type it as you would say it, ask the assistant, or tell Siri through a shortcut; a cheap model sorts it into aisles with an emoji. It learns how often each thing runs out and suggests it again when it is due. **Expenses**: what the household shares — who paid what for whom, balances, the fewest payments that settle everybody, last month's electricity and gas (from Spending) offered as bills to split, the year in charts (a bar a month against the year before, what it went on, who paid; a month or category tapped filters the list), a search over every movement, and an icon for each expense that the AI picks after it is saved (and again when its description changes); kept in Settle Up's data format, exported as Settle Up JSON or a spreadsheet and imported back. |
| **[Nutrition](docs/nutrition.md)** | Private food and fasting journal, training, weight forecasts, local body measurements and a hidden daily recap in Live. |
| **Songbook** | Casa › Tools › Cancionero: a photo of a song sheet becomes its words with the handwritten chords over them, in an editor where a chord is dragged to its letter. The chords others have written for each song are found by themselves: they fill the songs that have none, and are offered line by line where the house's own are missing something. Each song has a recording to hear. The chosen songs make a PDF to print, with or without chords, 1, 2 or 4 a page, as a booklet or compact, and a QR lets anybody follow them on their own phone for a day. Singing together, somebody leads from a tablet and decides, with a swipe, which of the songs the guests ask for go in the queue. |
| **Intercom** | A sound, a recorded voice message, a few spoken words or several of them on the speakers (HomePods, Sonos…, or the Echo of a room without one, in Alexa's voice) of the rooms you choose: from Casa › Tools › Interfono, from each room's panel, from the assistant or from an MCP client. The sounds are the files in Home Assistant's `/media/avisos`; the words use its text-to-speech. |
| **Appliances** | Under the rooms, when Home Assistant has Home Connect, LG ThinQ, LG webOS or Cookidoo: the Bosch oven, hob and dishwasher, the LG washer and TV, the Thermomix. State, program and time left, big controls, and an estimate of their kWh and cost. |
| **Assistant** | The sparkle button: a chat and a voice that drive the house with your own OpenAI key, and a workshop that writes automations and scripts for you to save. Nothing is kept. |
| **Settings** | Behind the button in the corner. On top, the home's checkup: one button asks Home Assistant, the Supervisor and Atalaya's guards at once and scores the house out of 100, by area (Home Assistant, server, Zigbee, devices, automations, Atalaya): repairs, integrations that do not start, apps stopped that should run, disk, backups, Zigbee devices without signal, devices offline (an appliance switched off is only a note), low batteries, stuck thermometers, automations that failed or name entities that no longer exist. Anything can be ignored, and with an OpenAI key the AI says what to do first; a button in the top bar shows up while something needs a look. Then this device's language and theme, the installation at a glance and batteries; the integrations installed, discovered on the network, and added by recent Home Assistant releases; and the routines: scripts and scenes, then automations grouped by their `Group · name` prefix, with when they last ran, run-now and enable. What the assistant wrote has a group of its own there, each with the person who saved it: tap one to hand it to somebody else or delete it. |

Taps take effect on screen at once and Home Assistant confirms them a moment
later; if it does not, the page goes back to what is true. The bell in the top
bar holds Home Assistant's notifications; dismissing one here dismisses it in
Home Assistant too.

Spanish and English, following the language Home Assistant is set to. Light and
dark themes, following the system. On a phone, "Add to Home Screen" gives it its
own icon and a full-screen window.

## Install it on Home Assistant

Atalaya is packaged as a Home Assistant app (what used to be called an add-on),
so it needs Home Assistant OS or a Supervised installation, on `amd64` or
`aarch64`.

1. In Home Assistant open the app store and add this repository's URL under
   **Repositories**: `https://github.com/aitirga/atalaya`
2. Install **Atalaya** and start it. The image is built on the machine itself,
   which takes under a minute.
3. Open `http://homeassistant.local:8099` (or the machine's IP address, port 8099).

It is a page of its own, not a panel inside Home Assistant, and it has **no
login**: anyone who can reach port 8099 can see the house and switch things.
That is meant for a home network you trust. Locks and alarm panels are never
controllable from it.

Footprint: a 59 MB image and about 65 MB of memory.

### Spotify and party guests

In **Casa › Tools › Spotify**, search and add songs to the current playlist.
The household moderators can choose a list, change the order, discard requests
and play it on the living room HomePods. **Settings › System** connects the
Spotify account and makes a party QR for a few hours, printed on a page of its
own. Guests who scan it get Atalaya with three tabs: the 3D house map with its
temperature chart and lights, the TV remote and the Spotify list. Nothing else of the house reaches
them. See [setup and permissions](atalaya/DOCS.md#spotify-and-event-guests).

For a shared output with an Echo Studio, see [Bluetooth and Sendspin setup](docs/echo-studio.md).

### From anywhere, through Tailscale

Install the **Tailscale** app (Home Assistant Community Apps repository), start
it, open its web UI and sign in to your tailnet. Then, from any device on the
tailnet:

- `http://homeassistant:8099` with MagicDNS, or
- `http://homeassistant.<your-tailnet>.ts.net:8099`, or
- `http://<the Tailscale IP>:8099`.

Everyone on your tailnet can use Atalaya, like everyone on your Wi-Fi.

### Options

| Option | Default | |
| --- | --- | --- |
| `language` | `auto` | `es` or `en` for every visitor; `auto` uses Home Assistant's language, then the browser's. Each visitor can still switch it from the top bar. |
| `allowed_hosts` | none | Extra host names to answer to, for example a name you give it on your router. |

Atalaya only answers to IP addresses, `.local`, `.lan`, `.home.arpa` and
`.ts.net` names, and single-word host names. Any other name is refused, so a
website cannot point its own domain at your Beelink and drive Atalaya through a
visitor's browser. That is what `allowed_hosts` is for when you need another name.

## Run it on your computer

```bash
just setup    # install dependencies, create .env
just demo     # an invented house on http://127.0.0.1:8099
just dev      # your own Home Assistant, using HA_URL and HA_TOKEN from .env
```

`just dev` needs a long-lived access token (Home Assistant › your profile ›
Security). It listens on `127.0.0.1` only: in this mode the page has no login of
its own, so do not expose it to the network.

Run `just` for the full list of commands.

## How it talks to Home Assistant

```
browser ──WebSocket──▶ Atalaya server ──WebSocket──▶ Home Assistant Core
          curated API                   full API (admin)
```

The server keeps one connection to Home Assistant and one copy of the state,
and pushes changes to every open browser. Inside Home Assistant that connection
uses the Supervisor's token, which has administrator rights, so the browser is
never given a pass-through. It can only send three kinds of request, each
checked in [`policy.py`](atalaya/atalaya_server/policy.py):

- **call** a service from a fixed list (lights, switches, climate, covers,
  scripts, scenes, automations and a few more), aimed at entities of that same
  domain. Locks and alarm panels are deliberately not on the list.
- **history** of sensors, for the charts.
- **integrations**, read-only.

There is no login at home: the home network and the tailnet are the boundary.
Every service call is logged with the address of the device that made it (see
the app's Log tab).

The internet is another matter. With the `public_host` option Atalaya answers
at that name over HTTPS (a Let's Encrypt certificate it gets and renews itself)
on a port of its own, and there only to devices somebody of the house let in,
once each, by typing the code the new device shows or by sending it an
invitation link; each device can be renamed, paused or removed in Settings. See
"From outside" in the
app's Documentation tab.

Where people are is the one thing not everybody gets. A device is recognised as
its owner's (by the phones Home Assistant follows, or the `people_devices`
option) and its browser is sent that person's presence only; the person linked
to Home Assistant's owner account is sent everybody's. See `viewer.py`.

## The assistant and the MCP server

```
browser ──HTTP──▶ Atalaya ──Responses API──▶ OpenAI          (chat, "create")
browser ══WebRTC══════════════════════════▶ OpenAI Realtime  (voice; Atalaya opens the call with the
browser ──HTTP──▶ Atalaya  tools the voice calls             page's offer and runs the tools it relays)
MCP client ──HTTP /mcp + bearer token──▶ Atalaya             (Claude Code, Claude Desktop…)
```

One list of tools ([`tools.py`](atalaya/atalaya_server/tools.py)) serves the MCP
server, the chat and the voice: the house at a glance, search, states, history,
service calls (through `policy.py`), the appliances and their energy, the
routines, and drafting or saving automations and scripts. Saving is MCP-only;
the page drafts and a person saves. Generated configs are checked in
[`automation.py`](atalaya/atalaya_server/automation.py) against the same list
as the dashboard. Appliances are recognised in
[`appliances.py`](atalaya/atalaya_server/appliances.py) by integration and by
the suffixes Home Assistant gives their entities.

Locally, `just dev` and `just demo` use `OPENAI_API_KEY` from `.env`; the voice
works on `http://127.0.0.1:8099` because browsers treat localhost as secure.

## The shopping list and Siri

```
page, chat, voice, MCP ──▶ Atalaya ──Responses API (quick_model)──▶ OpenAI   free text → items
Siri shortcut ──POST /api/shopping/siri "leche y pan"──▶ Atalaya ──▶ "Apuntado: leche y pan."
```

[`shopping.py`](atalaya/atalaya_server/shopping.py) keeps the list in one JSON
file in the data folder, learns each product's aisle (a person's choice wins)
and its rhythm from the purchases, and turns sentences into actions: add,
remove, bought, read. [`shopping_routes.py`](atalaya/atalaya_server/shopping_routes.py)
serves the page's buttons and Siri. The Shortcuts app sends no `Origin`, so the
Siri route accepts requests without one and refuses any from another site, like
the rest of the page. `just siri-shortcut <address>` builds the shortcut and,
on a Mac, signs it.

## Layout

```
repository.yaml        makes this repository installable from Home Assistant
atalaya/               the app
  config.yaml          app manifest (ingress, architectures)
  Dockerfile
  atalaya_server/      aiohttp server: hub.py (shared state), ha.py (Home Assistant),
                       demo.py (invented house), policy.py, app.py; tools.py, mcp.py,
                       ai.py, assistant_routes.py, appliances.py, automation.py,
                       shopping.py, shopping_routes.py
  web/                 the page: Preact + htm as plain ES modules, no build step
tools/build_catalog.py the list of integrations added per Home Assistant release
tests/
```

There is no bundler: the browser loads the modules in `web/static/js` as they
are, and Preact with htm is vendored in `web/static/vendor` so the page works
without internet access.

## Changing it and releasing

Home Assistant offers an update when the `version` in `atalaya/config.yaml` on
`main` goes up, and builds the new image itself. Everything else you push is
ignored by installed copies. Day-to-day work goes on `dev`; `main` is what was
last shipped plus anything on its way.

```bash
just demo                              # try the change locally
git commit -am "feat: ..." && git push # on dev: CI lints and tests (about 20 s)
just ship 0.2.0 "What changed"         # checks, pushes dev and main, releases and installs at home
```

`just ship` runs `just check`, pushes the commit to `dev` and `main` in one
push, starts the **Release** workflow and, once it has published, runs
`just deploy`. The release does not repeat the checks: it waits for the CI run
on that very commit (whichever of `dev` or `main` passes first) and only runs
lint and tests itself when there is none. A commit that already passed on `dev`
is not checked again on `main`. Only when it passes does the release write the
new version and the changelog entry to `main`, tag `v0.2.0` and create the
GitHub release; `dev` then follows `main` so the next ship is a fast-forward.

The app image is built in CI only when what goes into it changed since the last
release (`atalaya/Dockerfile`, `atalaya/requirements.txt`): the code is covered
by the tests, and Home Assistant builds the image on the device anyway. arm64
is built too but never holds anything up (it is emulated, and slow). Run the
**CI** workflow by hand with *images* ticked to build them regardless.
`just release 0.2.0 "..."` alone publishes what is already on `main`.

After that the update arrives one of three ways:

- on its own, if **Auto update** is on for the app (Home Assistant refreshes its
  app store a few times a day);
- from the app's page in Home Assistant, with **Update**;
- at once with `just deploy`, which asks the Home Assistant in `.env` to refresh
  the store and install the update.

## The list of new integrations

The "New in Home Assistant" table is a snapshot of the release notes (2026.8 to
2026.11, checked on 2026-11-30), kept in `tools/build_catalog.py`. To add a
release, append its block there and run `just catalog`.

## Development

```bash
just check     # ruff and the tests, as CI runs them
just image     # build the app image the way the Supervisor does
just image-run # run that image against the demo house
```

The tests run the server against the demo house and against a stand-in Home
Assistant that speaks the same WebSocket protocol; none of them needs a real
installation.
