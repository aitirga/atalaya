"""Atalaya's Chrome: a profile of its own, driven through the DevTools protocol (CDP).

Chrome is started with its own user data folder (since Chrome 136 the debugging port is refused on
the everyday profile, and this way the PC's own Chrome, its tabs and its sessions are not touched)
and its debugging port on 127.0.0.1, which only this PC can reach. Sign in to YouTube or Twitch in
it once and it stays signed in.

A link opens in the window Chrome already has, or starts it at full screen. Once the page has a
video, the player is put at full screen (its own container, so the site's controls stay) and
playing. Play/pause, mute and jumps act on that video element, the same on YouTube and Twitch.

The shield, for matches watched later: the page is all hidden but the video's pixels, laid over the
whole screen, and Atalaya's own layer (a jump, the speed, the standings). It hides by what it keeps,
not by what the sites call their controls, so a bar, a length, a chapter, a suggestion or an end
screen they add tomorrow is hidden too. It is put on each new document by a CDP connection kept open
for it (a script added that way lasts as long as the connection), before the page draws anything; a
video that ends is paused and blacked out instead of the next one starting. Nothing it reports says
how long a video is or how much is left: a jump past the end stops a few seconds short of it, quietly.

Upscaling to 4K: on an NVIDIA RTX card the driver can upscale the video with its neural network
(RTX Video Super Resolution) when the player asks for it, as Chrome does on every video it shows
through the GPU, unless it was started with `--disable_vp_super_resolution`; it also turns SDR video
into HDR on an HDR screen (RTX Video HDR) unless `--disable_vp_auto_hdr`. Those switches are how
Atalaya turns it off and on: off, Chrome shows the video as it comes (see nvidia.py for the driver's
own setting). Chrome lists them among its GPU workarounds, which is how it is known what the Chrome
running does, even one started by an earlier run of this program.

A switch only takes at Chrome's start, so the change is made by a twin: a second Chrome with a
profile and a port of its own (the same profile cannot be open twice: a Chrome started on it hands
the link to the one running and quits, switches and all). The twin starts behind the one on screen,
signed in with its cookies and without a sound, opens the same page, waits paused a few seconds
ahead of it in a recorded video and starts when it gets there; then it gets the sound and the old
one closes over it. The next change goes back to the first profile, the other way round.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

log = logging.getLogger("atalaya-pc")

PORT = 9229
SCOUT_PORT = 9232  # the scout's (the twins have 9229 and 9230)
SCOUT_WIDTH, SCOUT_HEIGHT = 1280, 720
# A frame for the AI to read the teams on: within 910×512, two of the 512-px tiles OpenAI bills an image by
# (960×540 took four), nearly as sharp; and small to send.
SCOUT_SHOT_WIDTH, SCOUT_SHOT_HEIGHT, SCOUT_SHOT_QUALITY = 910, 512, 60
SCOUT_SEEK_SECONDS = 20.0  # for a moment to be loaded and drawn
SCOUT_OPEN_SECONDS = 40.0  # more for the page's first load
SCOUT_AD_SECONDS = 90.0  # ads before a moment are waited out this long at most
SCOUT_NEAR = 15.0  # a frame this close to the moment asked is that moment
START_SECONDS = 20.0
VIDEO_WAIT_SECONDS = 25.0
# A Chrome that has just started is still putting its own window at full screen and may turn the
# video's down, or drop it a moment later: it is asked again, and checked a while after it says yes.
FULLSCREEN_TRIES = 8
FULLSCREEN_SETTLE_SECONDS = 1.5
CALL_SECONDS = 10.0
# Upscaling: the switches that keep Chrome from asking the driver to touch its videos, as Chrome
# names them: RTX Video Super Resolution, and RTX Video HDR (SDR made HDR on an HDR screen).
NO_UPSCALING = ("disable_vp_super_resolution", "disable_vp_auto_hdr")
NVIDIA = 0x10DE  # the PCI vendor id of NVIDIA's cards
QUIT_SECONDS = 15.0  # how long a Chrome told to close may take to let go of its profile
TWIN = "-2"  # the twin's profile is this one's folder with this after its name, on the next port
# Chrome keeps drawing and playing a window that is covered (by its twin, while it gets ready
# behind it) instead of treating it as a hidden tab, which pauses a muted video.
KEEP_DRAWING = (
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-media-suspend",
    "--disable-features=CalculateNativeWinOcclusion",
)
# The cookies that sign the twin in: what Storage.setCookies takes of what Storage.getCookies gives.
COOKIE_KEYS = (
    "name",
    "value",
    "domain",
    "path",
    "secure",
    "httpOnly",
    "sameSite",
    "expires",
    "priority",
    "sourceScheme",
    "sourcePort",
    "partitionKey",
)

# The element each site puts at full screen with its own button; else the video itself.
PLAYERS = (
    "#movie_player",  # YouTube
    "[data-a-target='video-player']",  # Twitch
    ".video-player__container",
    "#injected-channel-player",  # Kick's
)
# Sites whose page will not keep its player at full screen (Kick's live page leaves it a moment later, its
# video alone too): they always play under the shield, which fills the screen with the video itself.
SHIELDED_HOSTS = ("kick.com",)


def always_shielded(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == site or host.endswith("." + site) for site in SHIELDED_HOSTS)


# The remote and the shield must agree even on pages that preload previews alongside the player.
_PLAYER_VIDEOS = json.dumps(", ".join(f"{selector} video" for selector in PLAYERS))
_PICK = f"""
() => {{
  const players = [...document.querySelectorAll({_PLAYER_VIDEOS})];
  const videos = players.length ? players : [...document.querySelectorAll('video')];
  const marked = videos.find(v => v.hasAttribute('data-atalaya-video'));
  const playing = v => !v.paused && v.readyState > 0;
  if (marked && playing(marked)) return marked;
  return videos.find(playing) || (marked?.readyState && marked)
    || videos.find(v => v.readyState > 0) || videos[0] || null;
}}
"""
_VIDEO = f"(window.__atalayaShield?.video?.() || ({_PICK})())"
# Twitch's gates before a stream plays: «Start watching» on a stream with content labels (gambling,
# mature games…), and the older one for mature streams. Nothing plays until one is pressed, and the
# shield hides them: they are pressed here, on every look at the page.
_GATES = (
    '[data-a-target="content-classification-gate-overlay-start-watching-button"]',
    '[data-a-target="player-overlay-mature-accept"]',
    'button[data-testid="mature"]',  # Kick's «I am 18+» on a channel for adults
    "#onetrust-reject-all-handler",  # Kick's cookie banner: «Reject All»
)
GATE_JS = f"""
(() => {{
  for (const selector of {json.dumps(list(_GATES))}) {{
    const button = document.querySelector(selector);
    if (button) {{ button.click(); return true; }}
  }}
  return false;
}})()
"""
# What keeps a page from playing: YouTube's cookie dialog, a player's error, or a Twitch channel that
# is not live (its page shows the offline carousel and its player has nothing to load).
_BLOCKED = """
(() => {
  const visible = selector => document.querySelector(selector)?.getClientRects().length;
  if (document.querySelector('[data-a-target="home-offline-carousel"]')
      && ![...document.querySelectorAll('video')].some(v => v.readyState > 0)) return 'offline';
  if (visible('ytd-consent-bump-v2-lightbox tp-yt-paper-dialog')) return 'consent';
  if (visible('#movie_player .ytp-error-content-wrap-reason') || window.__atalayaShield?.video?.()?.error)
    return 'error';
  return null;
})()
"""

# How the video `v` stands as a broadcast, and between which two moments a jump may land (`first` and
# `last`: the start, and a few seconds before the end or the live edge). The sites do not agree:
# - A video has a length. One that has not loaded yet has none (NaN): that is not a broadcast.
# - Twitch's broadcast has no length (Infinity) and says it can be sought up to 2^30 seconds; set
#   there, its player stops for good. Only what it has loaded can be reached.
# - YouTube's broadcast does have a length, an hour past its live edge, and its player counts from the
#   broadcast's start, `shift` seconds before the video element does: the player says it is one
#   (getVideoData), where its edge is (getProgressState) and takes the jumps (seekTo, in its own count).
# - Any other broadcast that can be gone back in says so itself (seekable).
# Every script that answers with _STATE runs this first, right after finding `v`.
_SPAN = """
const yt = v.closest('#movie_player');
const ytLive = yt?.getVideoData?.()?.isLive === true;
const clock = ytLive ? yt.getProgressState?.() : null;
const shift = clock && isFinite(clock.offset) ? clock.offset : 0;
const live = v.duration === Infinity || ytLive;
const far = v.seekable.length ? v.seekable.end(v.seekable.length - 1) : Infinity;
const loose = live && !clock && (ytLive || !(far - v.currentTime < 86400));
const kept = loose ? v.buffered : v.seekable;
const from = kept.length ? kept.start(0) : loose ? v.currentTime : 0;
const upto = kept.length ? kept.end(kept.length - 1) : v.currentTime;
const first = clock && isFinite(clock.seekableStart) ? clock.seekableStart - shift : from;
const edge = clock && isFinite(clock.seekableEnd) ? clock.seekableEnd - shift : upto;
const last = live ? edge - 2 : isFinite(v.duration) ? Math.max(0, v.duration - 3) : v.currentTime;
const jump = (to) => {
  if (typeof yt?.seekTo === 'function') yt.seekTo(to + shift, true);
  else v.currentTime = to;
};
"""
# What each media action does on that video; every one answers with the video's state, which never
# carries its length: only whether it is a broadcast and, when the site says where its live edge is,
# how many seconds behind it (`behind`; None when it does not, as on Twitch).
# Also how tall the video is and the screen in its own pixels, to say what upscaling turns it into.
_STATE = (
    "({paused: v.paused, muted: v.muted, volume: Math.round(v.volume*100), time: v.currentTime, live,"
    " behind: live && !loose ? Math.max(0, Math.round(edge - v.currentTime)) : null,"
    " rate: v.playbackRate, ended: !!window.__atalayaEnded, height: v.videoHeight,"
    " screen: Math.round((globalThis.screen?.height || 0) * (globalThis.devicePixelRatio || 1))})"
)
_RESUME = """
if (window.__atalayaEnded) {
  window.__atalayaEnded = false;
  window.__atalayaShield?.mark();
  window.__atalayaLayer?.({view:'hide'});
}
"""
# YouTube may swap the media source for an ad while resuming a jump. Its player handles that
# transition, whereas play() on the previous source rejects with AbortError. Twitch drops a paused
# broadcast: asked to play, its player loads it again and that same error is all play() says, while
# the broadcast starts. An AbortError is the site taking over, not a failure.
_PLAY = (
    _RESUME
    + """
const player = v.closest('#movie_player');
if (typeof player?.playVideo === 'function') player.playVideo();
else {
  try { await v.play(); } catch (error) { if (error.name !== 'AbortError') throw error; }
}
"""
)
_PAUSE = """
const player = v.closest('#movie_player');
if (typeof player?.pauseVideo === 'function') player.pauseVideo();
else v.pause();
"""
MEDIA = {
    "play_pause": f"if (v.paused) {{ {_PLAY} }} else {{ {_PAUSE} }}",
    "play": _PLAY,
    "pause": _PAUSE,
    "mute": "v.muted = !v.muted;",
    "full_volume": "v.volume = 1;",
    "live": f"""
if (live && typeof yt?.seekToLiveHead === 'function') yt.seekToLiveHead();
else if (live && last > v.currentTime) jump(last);
{_PLAY}""",
    "state": "",
}
MAX_JUMP = 3600  # seconds, either way
RATES = (1.0, 1.25, 1.5, 2.0, 4.0)

# The shield: hide everything but the marked video and Atalaya's layer (outside <body>).
SHIELD_CSS = """
html, body { background: #000 !important; overflow: hidden !important; }
body * { visibility: hidden !important; }
video::-webkit-media-controls { display: none !important; }
html, body, body * { cursor: none !important; }
[data-atalaya-path] { transform: none !important; filter: none !important; contain: none !important;
  clip-path: none !important; overflow: visible !important; opacity: 1 !important; }
video[data-atalaya-video] { visibility: visible !important; position: fixed !important; inset: 0 !important;
  width: 100vw !important; height: 100vh !important; max-width: none !important; max-height: none !important;
  margin: 0 !important; object-fit: contain !important; background: #000 !important; transform: none !important;
  z-index: 2147483646 !important; }
"""

# Ads: whether one is on (YouTube marks its player, Twitch shows a label) and, when the house wants it,
# YouTube's «Skip» pressed as soon as it shows up, every half second; idempotent, with or without the
# shield (the button is hidden then, but a click still reaches it). A page that ignores that click gets
# a real one from Chrome (Chrome.state). Nothing is blocked: an ad that cannot be skipped plays.
ADS_JS = """
(() => {
  if (!window.__atalayaAds) {
    const skip = '.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern, '
      + '.ytp-ad-skip-button-slot button, button[id^="skip-button"]';
    const shown = (e) => (e.checkVisibility ? e.checkVisibility() : e.getClientRects().length > 0);
    const ads = {
      on() {
        return !!document.querySelector('#movie_player.ad-showing, [data-a-target="video-ad-label"], '
          + '[data-a-target="video-ad-countdown"]');
      },
      button() { return [...document.querySelectorAll(skip)].find(shown) || null; },
      tick() {
        if (!window.__atalayaSkipAds || !ads.on()) return;
        const button = ads.button();
        if (button) { button.click(); ads.pressed = (ads.pressed || 0) + 1; }
      },
      pressed: 0,
    };
    window.__atalayaAds = ads;
    setInterval(() => ads.tick(), 500);
  }
  window.__atalayaSkipAds = %(skip)s;
  const ads = window.__atalayaAds;
  return {ad: ads.on(), skippable: !!(window.__atalayaSkipAds && ads.on() && ads.button()), pressed: ads.pressed};
})()
"""

# Puts YouTube's «Skip» where a real click reaches it (over the video, unseen) and says where it is.
_SKIP_SPOT = """
(() => {
  const button = window.__atalayaAds?.button();
  if (!button) return null;
  const put = (key, value) => button.style.setProperty(key, value, 'important');
  for (const [key, value] of [['visibility', 'visible'], ['position', 'fixed'], ['left', '0'], ['top', '0'],
    ['width', '120px'], ['height', '60px'], ['opacity', '0'], ['z-index', '2147483647'], ['pointer-events', 'auto']])
    put(key, value);
  const box = button.getBoundingClientRect();
  return {x: box.left + box.width / 2, y: box.top + box.height / 2};
})()
"""

# Installed in the page (again on each new document while the shield is on): idempotent.
SHIELD_JS = """
(() => {
  if (window.__atalayaShield) { window.__atalayaShield.on(); return true; }
  const css = %(css)s;
  const pick = %(pick)s;
  // A stylesheet made here, not a <style>: it needs no <html> yet (this runs before the page has one)
  // and no rebuild of the page can take it out.
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(css);
  let active = false;
  let selected = null;
  const unmark = () => {
    document.querySelectorAll('[data-atalaya-video],[data-atalaya-path]').forEach(e => {
      e.removeAttribute('data-atalaya-video'); e.removeAttribute('data-atalaya-path');
    });
  };
  const keepStyle = () => {
    const sheets = document.adoptedStyleSheets;
    if (!sheets.includes(sheet)) document.adoptedStyleSheets = [...sheets, sheet];
  };
  const mark = () => {
    if (!active) return;
    keepStyle();
    if (window.__atalayaEnded) return;
    const v = pick();
    if (v === selected && (!v || v.hasAttribute('data-atalaya-video'))) return;
    selected = v;
    unmark();
    if (!v) return;
    v.setAttribute('data-atalaya-video', '');
    for (let e = v.parentElement; e && e !== document.body; e = e.parentElement) {
      e.setAttribute('data-atalaya-path', '');
    }
  };
  const ended = (event) => {
    if (!active || event.target !== selected || selected.closest('.ad-showing')) return;
    window.__atalayaEnded = true;
    event.target.pause();
    unmark();
    if (window.__atalayaLayer) window.__atalayaLayer({view: 'end'});
  };
  const playing = (event) => {
    // After an end, whatever starts on its own (the next video) is paused until somebody asks.
    if (!active || event.target.tagName !== 'VIDEO') return;
    if (window.__atalayaEnded) event.target.pause();
    else mark();
  };
  const observer = new MutationObserver(() => mark());
  const shield = {
    on() {
      active = true;
      keepStyle();
      observer.observe(document, {childList: true, subtree: true});
      mark();
    },
    off() {
      active = false; selected = null; observer.disconnect(); unmark();
      document.adoptedStyleSheets = document.adoptedStyleSheets.filter(s => s !== sheet);
      window.__atalayaEnded = false;
      window.__atalayaLayer?.({view: 'hide'});
    },
    video: () => active && selected?.isConnected ? selected : null,
    mark,
  };
  document.addEventListener('ended', ended, true);
  document.addEventListener('play', playing, true);
  document.addEventListener('playing', playing, true);
  document.addEventListener('loadeddata', () => mark(), true);
  window.__atalayaShield = shield;
  shield.on();
  return true;
})()
"""

SHIELD_OFF_JS = "(() => { if (window.__atalayaShield) window.__atalayaShield.off(); return true; })()"

# Atalaya's layer on the TV: a closed shadow root at the top, drawn only with textContent.
LAYER_JS = """
(() => {
  if (window.__atalayaLayer) return true;
  const host = document.createElement('div');
  host.setAttribute('data-atalaya-layer', '');
  host.style.cssText = 'all: initial; position: fixed; inset: 0; z-index: 2147483647; pointer-events: none;'
    + ' visibility: visible !important;';
  const root = host.attachShadow({mode: 'closed'});
  // Built node by node: YouTube refuses innerHTML (Trusted Types), and nothing here is HTML anyway.
  const look = document.createElement('style');
  look.textContent = ':host{all:initial} .box{position:absolute;font:500 28px/1.3 system-ui,"Segoe UI",sans-serif;'
    + 'color:#fff;background:rgba(12,14,20,.78);border-radius:22px;padding:22px 28px;backdrop-filter:blur(14px);'
    + 'box-shadow:0 10px 40px rgba(0,0,0,.45);opacity:0;transition:opacity .25s}'
    + '.box.on{opacity:1} .toast{left:50%;bottom:9vh;transform:translateX(-50%);font-size:40px;font-weight:650}'
    + '.panel{right:4vw;top:6vh;transform-origin:top right;min-width:34vw;font-size:3.1vh;padding:.75em 1em}'
    + 'h2{font-size:1.1em;margin:0 0 .45em;font-weight:700} table{border-collapse:collapse;width:100%}'
    + 'td{padding:.17em .45em;white-space:nowrap;font-variant-numeric:tabular-nums}'
    + 'tr:nth-child(odd) td{background:rgba(255,255,255,.06)} td:first-child{opacity:.7}'
    + '.end{left:50%;top:50%;transform:translate(-50%,-50%);font-size:44px;font-weight:650}'
    // The AI's boards: a table, results, a bracket by rounds, a note (esports_board.py on the server).
    + 'h3{font-size:.72em;margin:.8em 0 .35em;font-weight:650;opacity:.65;text-transform:uppercase;'
    + 'letter-spacing:.05em}'
    + 'tr.head td{opacity:.55;font-size:.72em;background:none} td.num{text-align:right}'
    + 'tr.in td:first-child{box-shadow:inset 4px 0 #3ddc84} tr.out td{opacity:.45}'
    + 'tr.me td{color:#ffd166;font-weight:700} td.win{font-weight:700} td.lose{opacity:.55}'
    + '.rounds{display:flex;gap:.9em;align-items:center} .round{display:grid;gap:.45em}'
    + 'h4{margin:0;font-size:.62em;font-weight:600;opacity:.6;text-align:center}'
    + '.m{background:rgba(255,255,255,.08);border-radius:12px;padding:.2em .6em;min-width:8.5em}'
    + '.m div{display:flex;justify-content:space-between;gap:1em;white-space:nowrap} .m .win{font-weight:700}'
    + '.m .lose{opacity:.5} .m.me{box-shadow:inset 0 0 0 2px #ffd166}'
    + 'p{margin:.7em 0 0;font-size:.78em;opacity:.85;max-width:38em}'
    + '.q{display:block;margin-top:.7em;font-size:.6em;opacity:.55;text-align:right}';
  const box = (kind) => { const div = document.createElement('div'); div.className = 'box ' + kind; return div; };
  const toast = box('toast'), panel = box('panel'), end = box('end');
  root.append(look, toast, panel, end);
  const fit = () => {
    const scale = Math.min(1, innerHeight * .88 / panel.offsetHeight, innerWidth * .92 / panel.offsetWidth);
    panel.style.transform = 'scale(' + scale + ')';
  };
  new ResizeObserver(fit).observe(panel);
  let timer = null;
  const place = () => {
    const parent = document.fullscreenElement || document.documentElement;
    if (host.parentElement !== parent) parent.appendChild(host);
  };
  const text = (value, size = 60) => String(value == null ? '' : value).slice(0, size);
  const node = (tag, kind, value) => {
    const made = document.createElement(tag);
    if (kind) made.className = kind;
    if (value != null) made.textContent = text(value);
    return made;
  };
  const scores = (score) => {
    const parts = String(score || '').split(/\\s*[-–:]\\s*/);
    return parts.length === 2 ? parts : ['', ''];
  };
  const day = (date) => {
    const when = new Date(date + 'T12:00:00');
    return isNaN(when) ? date : when.toLocaleDateString(undefined, {day: 'numeric', month: 'short'});
  };
  const side = (match, which) => match.winner === which ? 'win' : match.winner === 'none' ? '' : 'lose';
  const tableOf = (block) => {
    const table = node('table');
    const columns = (block.columns || []).slice(0, 3);
    if (columns.length) {
      const head = node('tr', 'head');
      head.append(node('td'), node('td'), ...columns.map((name) => node('td', 'num', name)));
      table.append(head);
    }
    for (const row of (block.rows || []).slice(0, 20)) {
      const kind = (row.mark === 'in' ? 'in' : row.mark === 'out' ? 'out' : '') + (row.followed ? ' me' : '');
      const tr = node('tr', kind);
      tr.append(node('td', '', row.rank || ''), node('td', '', row.team));
      for (const cell of (row.cells || []).slice(0, 3)) tr.append(node('td', 'num', cell));
      table.append(tr);
    }
    return table;
  };
  const resultsOf = (block) => {
    const table = node('table');
    for (const match of (block.matches || []).slice(0, 16)) {
      const tr = node('tr', match.followed ? 'me' : '');
      tr.append(node('td', '', match.round || (match.date ? day(match.date) : '')),
        node('td', side(match, 'a'), match.a), node('td', 'num', match.score || '–'),
        node('td', side(match, 'b'), match.b));
      table.append(tr);
    }
    return table;
  };
  const bracketOf = (block) => {
    const rounds = node('div', 'rounds');
    const byRound = new Map();
    for (const match of (block.matches || []).slice(0, 16)) {
      const name = match.round || '';
      if (!byRound.has(name)) byRound.set(name, []);
      byRound.get(name).push(match);
    }
    for (const [name, matches] of byRound) {
      const round = node('div', 'round');
      if (name) round.append(node('h4', '', name));
      for (const match of matches) {
        const box = node('div', 'm' + (match.followed ? ' me' : ''));
        const [a, b] = scores(match.score);
        for (const [which, team, score] of [['a', match.a, a], ['b', match.b, b]]) {
          const line = node('div', side(match, which));
          line.append(node('span', '', team), node('span', '', score));
          box.append(line);
        }
        round.append(box);
      }
      rounds.append(round);
    }
    return rounds;
  };
  window.__atalayaLayer = (data) => {
    place();
    const view = data && data.view;
    if (view === 'toast') {
      toast.textContent = text(data.text);
      toast.classList.add('on');
      clearTimeout(timer);
      timer = setTimeout(() => toast.classList.remove('on'), 1800);
    } else if (view === 'table') {
      panel.replaceChildren();
      const title = document.createElement('h2');
      title.textContent = text(data.title);
      const table = document.createElement('table');
      for (const row of (data.rows || []).slice(0, 24)) {
        const tr = document.createElement('tr');
        for (const cell of (row || []).slice(0, 6)) {
          const td = document.createElement('td');
          td.textContent = text(cell);
          tr.appendChild(td);
        }
        table.appendChild(tr);
      }
      panel.append(title, table);
      if (data.quality) panel.append(node('small', 'q', '▶ ' + data.quality));
      fit();
      panel.classList.add('on');
      window.__atalayaBoard = data.board || null;
    } else if (view === 'board') {
      panel.replaceChildren(node('h2', '', data.title));
      for (const block of (data.blocks || []).slice(0, 4)) {
        if (block.title) panel.append(node('h3', '', block.title));
        if (block.kind === 'table') panel.append(tableOf(block));
        else if (block.kind === 'results') panel.append(resultsOf(block));
        else if (block.kind === 'bracket') panel.append(bracketOf(block));
        else if (block.kind === 'note') {
          const note = node('p');
          note.textContent = text(block.text, 300);
          panel.append(note);
        }
      }
      if (data.quality) panel.append(node('small', 'q', '▶ ' + data.quality));
      fit();
      panel.classList.add('on');
      window.__atalayaBoard = data.board || null;
    } else if (view === 'end') {
      panel.classList.remove('on'); toast.classList.remove('on');
      window.__atalayaBoard = null;
      end.textContent = text(data.text || 'Fin');
      end.classList.add('on');
    } else {
      panel.classList.remove('on'); end.classList.remove('on'); toast.classList.remove('on');
      window.__atalayaBoard = null;
    }
    if (view !== 'end' && !window.__atalayaEnded) end.classList.remove('on');
    return true;
  };
  return true;
})()
"""
VIEWS = frozenset({"toast", "table", "board", "end", "hide"})
# Which of the remote's boards the layer shows («now»: «Tabla», «today»: «Hoy»), as Atalaya named it: the phone
# presses that tile while it is on the TV. Read by the state; the page drops it with the layer (a new page).
LAYER_BOARDS = frozenset({"now", "today"})
SHOWN_JS = "(() => { const b = window.__atalayaBoard; return b === 'now' || b === 'today' ? b : null; })()"
# The snapshot for the AI: wide enough to read a scoreboard, small enough for Atalaya's socket (256 KiB).
SNAPSHOT_WIDTH = 1280
SNAPSHOT_QUALITIES = (70, 55, 40)
MAX_SNAPSHOT = 200_000  # characters of base64
BLOCKS = frozenset({"table", "results", "bracket", "note"})
MARKS = frozenset({"in", "out", "none"})
WINNERS = frozenset({"a", "b", "none"})


def chrome_path() -> Path | None:
    """Where Chrome is installed: for everyone, or only for this user."""
    roots = [os.environ.get(name) for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for root in filter(None, roots):
        path = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if path.exists():
            return path
    return None


def media_script(action: str) -> str:
    if action in ("back10", "fwd10"):
        return seek_script(-10 if action == "back10" else 10)
    if action not in MEDIA:
        raise ValueError(f"unknown media action {action!r}")
    return f"(async () => {{ const v = {_VIDEO}; if (!v) return null; {_SPAN} {MEDIA[action]} return {_STATE}; }})()"


def shield_script() -> str:
    return SHIELD_JS % {"css": json.dumps(SHIELD_CSS), "pick": _PICK}


# The video's quality: the best the player offers, always (a site's «Auto» drops it when the PC is busy).
# YouTube through its player's own calls; Twitch through its player, found in the page's React tree.
# Answers {now, best, max} by the names the player shows ("1080p60"), or null when it cannot tell.
QUALITY_JS = """
(() => {
  const ensure = %(ensure)s;
  const yt = document.querySelector('#movie_player');
  if (yt && typeof yt.getAvailableQualityLevels === 'function') {
    const levels = (yt.getAvailableQualityLevels() || []).filter((level) => level !== 'auto');
    if (!levels.length) return null;
    const top = levels[0];
    if (ensure && yt.getPlaybackQuality() !== top && typeof yt.setPlaybackQualityRange === 'function')
      yt.setPlaybackQualityRange(top, top);
    const data = typeof yt.getAvailableQualityData === 'function' ? yt.getAvailableQualityData() || [] : [];
    const label = (level) => (data.find((item) => item.quality === level) || {}).qualityLabel || level;
    const now = yt.getPlaybackQuality();
    return {now: label(now), best: label(top), max: now === top};
  }
  const box = document.querySelector('[data-a-target="video-player"], .video-player');
  const fiber = box && Object.keys(box).find((key) => key.startsWith('__reactFiber$')
    || key.startsWith('__reactInternalInstance$'));
  let node = fiber ? box[fiber] : null, player = null;
  for (let depth = 0; node && depth < 150 && !player; depth++, node = node.return) {
    const found = node.memoizedProps && node.memoizedProps.mediaPlayerInstance;
    if (found) player = found.core || found;
  }
  if (!player || typeof player.getQualities !== 'function') return null;
  const size = (q) => [q.height || 0, q.framerate || 0, q.bitrate || 0];
  const better = (a, b) => { const x = size(a), y = size(b); return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]; };
  const qualities = [...(player.getQualities() || [])].sort((a, b) => better(b, a));
  const top = qualities[0];
  if (!top) return null;
  const auto = typeof player.isAutoQualityMode === 'function' && player.isAutoQualityMode();
  let now = typeof player.getQuality === 'function' ? player.getQuality() : null;
  let fixed = !auto;
  if (ensure && (auto || !now || now.group !== top.group)) {
    if (typeof player.setAutoQualityMode === 'function') player.setAutoQualityMode(false);
    player.setQuality(top);
    try { localStorage.setItem('video-quality', JSON.stringify({default: top.group})); } catch (error) {}
    now = top;
    fixed = true;
  }
  const name = (q) => String((q && q.name) || '').replace(/\\s*\\(.*\\)$/, '');
  return {now: name(now), best: name(top), max: fixed && !!now && now.group === top.group};
})()
"""


def quality_script(ensure: bool) -> str:
    return QUALITY_JS % {"ensure": "true" if ensure is True else "false"}


def quality_said(quality: Any) -> str:
    """The quality as the TV's layer says it, without words: «1080p60 ✓», or «720p → 1080p60» while it rises."""
    if not isinstance(quality, dict) or not quality.get("now"):
        return ""
    now, best = str(quality["now"])[:16], str(quality.get("best") or "")[:16]
    return f"{now} ✓" if quality.get("max") or not best or best == now else f"{now} → {best}"


def ads_script(skip: bool) -> str:
    return ADS_JS % {"skip": "true" if skip is True else "false"}


def seek_script(seconds: int) -> str:
    """Jump `seconds` (whole, either way, at most an hour), landing between the start and just before the end."""
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not -MAX_JUMP <= seconds <= MAX_JUMP:
        raise ValueError("a jump is a whole number of seconds, at most an hour either way")
    # Inside the final margin a forward jump must never rewind or keep restarting those seconds, and a
    # jump back never goes forward. YouTube coordinates unbuffered jumps with its own player,
    # including loading a new segment.
    target = (
        f"Math.max(v.currentTime, Math.min(last, v.currentTime + ({seconds})))"
        if seconds >= 0
        else f"Math.min(v.currentTime, Math.max(first, v.currentTime + ({seconds})))"
    )
    return f"""(() => {{
      const v = {_VIDEO};
      if (!v) return null;
      {_SPAN}
      const next = {target};
      if (next !== v.currentTime) {{
        {_RESUME if seconds < 0 else ""}
        jump(next);
      }}
      return {_STATE};
    }})()"""


# The scout: a Chrome of its own with no window and no sound, where the server looks at other moments
# of the video on the TV (to find the matches inside a broadcast) without touching what plays there.
SCOUT_SWITCHES = ("--headless=new", "--mute-audio", f"--window-size={SCOUT_WIDTH},{SCOUT_HEIGHT}")
# A moment of the video, there and drawn: its place, whether it can be drawn, and where it can go.
_AT = (
    "({time: v.currentTime, ready: v.readyState >= 2 && !v.seeking, live: !isFinite(v.duration),"
    " end: isFinite(v.duration) ? v.duration : (v.seekable.length ? v.seekable.end(v.seekable.length - 1) : 0)})"
)
# An ad playing in the video's place (YouTube's player says so, Twitch shows its label): its time and length
# are the ad's, not the video's.
_AD = (
    "!!document.querySelector('#movie_player.ad-showing, .html5-video-player.ad-showing,"
    ' [data-a-target="video-ad-label"], [data-a-target="video-ad-countdown"]\')'
)
# Only the foreground fullscreen video is eligible for frame generation. Estimate its
# cadence from media time so buffering and dropped frames do not masquerade as 24 fps.
MOTION_JS = f"""(() => {{
  const v = {_VIDEO};
  if (!v || v.paused || v.ended || v.readyState < 2 || window.__atalayaEnded || {_AD}
      || document.hidden || (!document.fullscreenElement && !v.hasAttribute('data-atalaya-video'))) return null;
  const frames = v.getVideoPlaybackQuality().totalVideoFrames;
  const prev = v.__atalayaFrames;
  const dt = v.currentTime - (prev?.time || 0);
  let fps = prev?.fps;
  if (prev && dt > 0.25 && dt < 6 && frames > prev.frames)
    fps = (frames - prev.frames) / dt;
  v.__atalayaFrames = {{time: v.currentTime, frames, fps}};
  return fps ? fps * v.playbackRate : null;
}})()"""
AT_JS = f"(() => {{ const v = {_VIDEO}; return v ? {{...{_AT}, ad: {_AD}}} : null; }})()"
# Where the picture is drawn on the page: the video's box without its black bands.
PICTURE_JS = f"""(() => {{
  const v = {_VIDEO};
  if (!v || !v.videoWidth) return null;
  const r = v.getBoundingClientRect(), ratio = v.videoWidth / v.videoHeight;
  const width = Math.min(r.width, r.height * ratio), height = width / ratio;
  return {{x: r.left + (r.width - width) / 2, y: r.top + (r.height - height) / 2, width, height}};
}})()"""
# The first of a Twitch channel's past broadcasts, on its videos page.
RECORDING_JS = (
    "(() => { const a = document.querySelector('a[href*=\"/videos/\"]');"
    " return a ? a.getAttribute('href').split('?')[0] : null; })()"
)


def resume_script(seconds: float) -> str:
    """Put the video back at `seconds` (where it was before Chrome was started again)."""
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or not 0 <= seconds <= 48 * 3600:
        raise ValueError("a moment inside a video, in seconds")
    return f"""(() => {{
      const v = {_VIDEO};
      if (!v) return null;
      {_SPAN}
      jump({seconds:.1f});
      return {_STATE};
    }})()"""


# Silence for a Chrome getting ready behind the one on screen: every video plays muted whatever the
# page says (the page is told what it asked, so a player does not keep «muted» as its choice), until
# __atalayaSpeak gives each the sound the other Chrome had.
HUSH_JS = """
(() => {
  if (window.__atalayaSpeak) return true;
  let hushed = true;
  const proto = HTMLMediaElement.prototype;
  const muted = Object.getOwnPropertyDescriptor(proto, 'muted');
  const quiet = v => { if (hushed && !muted.get.call(v)) muted.set.call(v, true); };
  Object.defineProperty(proto, 'muted', {
    configurable: true,
    enumerable: muted.enumerable,
    get() { return hushed && this.__atalayaWanted !== undefined ? this.__atalayaWanted : muted.get.call(this); },
    set(value) { if (hushed) { this.__atalayaWanted = !!value; quiet(this); } else muted.set.call(this, value); },
  });
  const play = proto.play;
  proto.play = function () { quiet(this); return play.call(this); };
  for (const kind of ['loadstart', 'play', 'playing', 'volumechange'])
    document.addEventListener(kind, e => e.target instanceof HTMLMediaElement && quiet(e.target), true);
  window.__atalayaSpeak = silent => {
    hushed = false;
    for (const v of document.querySelectorAll('video, audio')) {
      delete v.__atalayaWanted;
      muted.set.call(v, !!silent);
    }
  };
  return true;
})()
"""


def cue_script(seconds: float) -> str:
    """Put the video at `seconds`, paused: the twin waits there for the Chrome on screen to get there."""
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or not 0 <= seconds <= 48 * 3600:
        raise ValueError("a moment inside a video, in seconds")
    return f"""(() => {{
      const v = {_VIDEO};
      if (!v) return null;
      const player = v.closest('#movie_player');
      if (typeof player?.seekTo === 'function') {{
        player.pauseVideo(); player.seekTo({seconds:.2f}, true); player.pauseVideo();
      }} else {{ v.pause(); v.currentTime = {seconds:.2f}; }}
      return {{time: v.currentTime}};
    }})()"""


# Whether the twin's cued video can start at once: there, and with what follows already loaded.
CUED_JS = f"(() => {{ const v = {_VIDEO}; return !!v && !v.seeking && v.readyState >= 3; }})()"
# Where the video on screen is, as precisely as it is asked (the twin starts when it gets there).
WHERE_JS = f"(() => {{ const v = {_VIDEO}; return v ? {{time: v.currentTime, paused: v.paused}} : null; }})()"


def go_script(silent: bool, play: bool) -> str:
    """The twin's turn: the sound the other Chrome had and, when it waited paused, play."""
    start = (
        f"if (v) {{ {_RESUME} const player = v.closest('#movie_player');"
        " if (typeof player?.playVideo === 'function') player.playVideo(); else v.play(); }"
    )
    return (
        f"(() => {{ window.__atalayaSpeak?.({json.dumps(silent)}); const v = {_VIDEO};"
        f" {start if play else ''} return !!v; }})()"
    )


def speed_script(rate: float) -> str:
    if isinstance(rate, bool) or rate not in RATES:
        raise ValueError(f"the speed is one of {RATES}")
    return f"(() => {{ const v = {_VIDEO}; if (!v) return null; {_SPAN} v.playbackRate = {rate}; return {_STATE}; }})()"


def layer_script(data: dict[str, Any]) -> str:
    """Show `data` on Atalaya's layer: only known views, only text, cut to size (the page cuts again)."""
    view = data.get("view") if isinstance(data, dict) else None
    if not isinstance(view, str) or view not in VIEWS:
        raise ValueError(f"unknown layer view {view!r}")
    rows = data.get("rows") if isinstance(data.get("rows"), list) else []
    clean = {
        "view": view,
        "text": str(data.get("text") or "")[:60],
        "title": str(data.get("title") or "")[:60],
        "rows": [[str(cell)[:40] for cell in row[:6]] for row in rows[:24] if isinstance(row, list)],
        "blocks": [block for raw in _items(data.get("blocks"))[:4] if (block := _block(raw))],
        "quality": str(data.get("quality") or "")[:40],
        "board": data.get("board") if data.get("board") in LAYER_BOARDS else None,
    }
    return f"{LAYER_JS}; window.__atalayaLayer({json.dumps(clean)})"


def _items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _cut(value: Any, size: int) -> str:
    return str(value or "")[:size]


def _block(raw: Any) -> dict[str, Any] | None:
    """One block of a board, with only the fields the layer draws, each a string cut to size (or a flag)."""
    if not isinstance(raw, dict) or raw.get("kind") not in BLOCKS:
        return None
    rows = [
        {
            "rank": _cut(row.get("rank"), 6),
            "team": _cut(row.get("team"), 40),
            "cells": [_cut(cell, 12) for cell in _items(row.get("cells"))[:3]],
            "mark": row.get("mark") if row.get("mark") in MARKS else "none",
            "followed": row.get("followed") is True,
        }
        for row in _items(raw.get("rows"))[:20]
        if isinstance(row, dict)
    ]
    matches = [
        {
            "round": _cut(match.get("round"), 30),
            "date": _cut(match.get("date"), 10),
            "a": _cut(match.get("a"), 40),
            "b": _cut(match.get("b"), 40),
            "score": _cut(match.get("score"), 12),
            "winner": match.get("winner") if match.get("winner") in WINNERS else "none",
            "followed": match.get("followed") is True,
        }
        for match in _items(raw.get("matches"))[:16]
        if isinstance(match, dict)
    ]
    return {
        "kind": raw["kind"],
        "title": _cut(raw.get("title"), 60),
        "columns": [_cut(column, 10) for column in _items(raw.get("columns"))[:3]],
        "rows": rows,
        "matches": matches,
        "text": _cut(raw.get("text"), 300),
    }


def fullscreen_script() -> str:
    """Put the site's player (else the video) at full screen; answer whether something is."""
    players = json.dumps(list(PLAYERS))
    return (
        "(async () => { if (document.fullscreenElement) return true;"
        f" const v = {_VIDEO}; if (!v) return false;"
        f" const box = {players}.map(s => document.querySelector(s)).find(e => e && e.contains(v)) || v;"
        " try { await box.requestFullscreen(); } catch (e) { return false; }"
        " v.play(); return !!document.fullscreenElement; })()"
    )


class ChromeError(RuntimeError):
    pass


class Session:
    """One CDP connection (to the browser or to a page); calls are answered by their id."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self.ws = ws
        self._ids = itertools.count(1)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        number = next(self._ids)
        await self.ws.send_json({"id": number, "method": method, "params": params or {}})
        async with asyncio.timeout(CALL_SECONDS):
            async for message in self.ws:
                if message.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(message.data)
                if data.get("id") == number:
                    if "error" in data:
                        raise ChromeError(f"{method}: {data['error'].get('message')}")
                    return data.get("result") or {}
        raise ChromeError(f"{method}: Chrome closed the connection")


class Chrome:
    def __init__(self, profile: Path, port: int = PORT) -> None:
        self.profile = profile
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self._http: aiohttp.ClientSession | None = None
        self.shield = False  # whether the shield is wanted on what Chrome shows
        self.rate = 1.0  # the speed asked for: a site that puts it back to 1 is told again
        self.skip_ads = True  # YouTube's «Skip» pressed by itself (Atalaya says what the house wants)
        self.upscale = True  # Chrome may ask NVIDIA's driver to upscale its videos (Atalaya says)
        self.headless = False  # the scout: no window, no sound, a fixed size (see Scout)
        self.extra: tuple[str, ...] = ()  # more switches, after the rest (the painter's size, painter.py)
        self._gpu: tuple[str, dict[str, Any]] | None = None  # what the Chrome running said of its GPU
        self._hush: asyncio.Task[None] | None = None  # the connection that keeps it silent, getting ready
        self._keeper: asyncio.Task[None] | None = None
        self._kept: str | None = None  # the page the keeper holds the shield on
        self._shield_lock = asyncio.Lock()

    async def http(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5))
        return self._http

    async def close_session(self) -> None:
        await self._stop_keeper()
        await self._stop_hush()
        if self._http is not None:
            await self._http.close()

    async def _json(self, path: str, method: str = "GET") -> Any:
        async with (await self.http()).request(method, f"{self.base}{path}") as response:
            response.raise_for_status()
            return await response.json(content_type=None)

    async def running(self) -> bool:
        try:
            await self._json("/json/version")
            return True
        except (TimeoutError, aiohttp.ClientError, ValueError):
            return False

    @contextlib.asynccontextmanager
    async def _session(self, ws_url: str):
        async with (await self.http()).ws_connect(ws_url, max_msg_size=0) as ws:
            yield Session(ws)

    async def _browser(self):
        version = await self._json("/json/version")
        return self._session(version["webSocketDebuggerUrl"])

    async def _page(self) -> dict[str, Any] | None:
        targets = await self._json("/json/list")
        return next(
            (t for t in targets if t.get("type") == "page" and not t.get("url", "").startswith("devtools")), None
        )

    def _start(self, url: str) -> None:
        exe = chrome_path()
        if exe is None:
            raise ChromeError("Chrome is not installed on this PC")
        self.profile.mkdir(parents=True, exist_ok=True)
        args = [
            str(exe),
            f"--user-data-dir={self.profile}",
            f"--remote-debugging-port={self.port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required",
            *(SCOUT_SWITCHES if self.headless else ("--start-fullscreen", "--new-window")),
            *KEEP_DRAWING,
            *([] if self.upscale else [f"--{switch}" for switch in NO_UPSCALING]),
            *self.extra,
            url,
        ]
        flags = 0
        if sys.platform == "win32":  # Chrome outlives this program, and has no console
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(args, creationflags=flags, close_fds=True)  # noqa: S603 - Chrome, with fixed arguments

    async def gpu(self) -> dict[str, Any] | None:
        """The card Chrome draws with and whether it lets the driver upscale; None with Chrome closed.

        Asked once of each Chrome started (the browser's address changes with it).
        """
        if not await self.running():
            return None
        try:
            version = await self._json("/json/version")
            address = version["webSocketDebuggerUrl"]
            if self._gpu and self._gpu[0] == address:
                return self._gpu[1]
            async with self._session(address) as browser:
                info = (await browser.call("SystemInfo.getInfo")).get("gpu") or {}
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError, ValueError):
            return None
        devices = info.get("devices") or []
        card = next((d for d in devices if d.get("active")), devices[0] if devices else {})
        found = {
            "name": str(card.get("deviceString") or "")[:80],
            "nvidia": any(d.get("vendorId") == NVIDIA for d in devices),
            "upscaling": not set(NO_UPSCALING) <= set(info.get("driverBugWorkarounds") or []),
        }
        self._gpu = (address, found)
        return found

    async def gone(self) -> bool:
        """Wait for a Chrome told to close to be gone, so the next one starts on its own and with its switches.

        A Chrome started while the last one still holds the profile would hand it the link and quit.
        """
        loop = asyncio.get_running_loop()
        end = loop.time() + QUIT_SECONDS
        while loop.time() < end:
            if not await self.running():
                await asyncio.sleep(2.0)  # the port closes a moment before the processes end
                return True
            await asyncio.sleep(0.5)
        return False

    # --- the twin ---------------------------------------------------------------------------------

    def twin(self) -> Chrome:
        """The other of Atalaya's two Chromes, with its own profile and port, asked for what this one is."""
        name = self.profile.name
        if name.endswith(TWIN):
            other = Chrome(self.profile.with_name(name[: -len(TWIN)]), self.port - 1)
        else:
            other = Chrome(self.profile.with_name(name + TWIN), self.port + 1)
        other.skip_ads, other.upscale = self.skip_ads, self.upscale
        return other

    async def current(self) -> Chrome:
        """This Chrome or its twin: the one running, else the one used last (it holds the freshest sign-ins)."""
        twin = self.twin()
        if not await self.running() and (await twin.running() or _used(twin.profile) > _used(self.profile)):
            await self.close_session()
            return twin
        await twin.close_session()
        return self

    async def cookies(self) -> list[dict[str, Any]]:
        """Every cookie of this Chrome: what signs its twin in to the same sites."""
        async with await self._browser() as browser:
            return list((await browser.call("Storage.getCookies")).get("cookies") or [])

    async def _set_cookies(self, cookies: list[dict[str, Any]]) -> None:
        params = []
        for cookie in cookies:
            param = {key: cookie[key] for key in COOKIE_KEYS if key in cookie}
            if cookie.get("session") or not isinstance(param.get("expires"), int | float) or param["expires"] <= 0:
                param.pop("expires", None)
            params.append(param)
        async with await self._browser() as browser:
            try:
                await browser.call("Storage.setCookies", {"cookies": params})
            except ChromeError:  # one it will not take spoils them all: one by one, then
                for param in params:
                    with contextlib.suppress(ChromeError):
                        await browser.call("Storage.setCookies", {"cookies": [param]})

    async def start_hushed(self, url: str, shield: bool, cookies: list[dict[str, Any]]) -> dict[str, Any]:
        """Start this Chrome on `url` without a sound and signed in with `cookies`: to take over from its twin.

        Its page is silenced from the first document on, by a connection kept open until go().
        """
        if await self.running():  # left by a change cut short
            await self.quit()
            await self.gone()
        self._start("about:blank")
        await self._started()
        await self._set_cookies(cookies)
        page = await self._page()
        if page is None:
            raise ChromeError("Chrome has no page open")
        ready = asyncio.get_running_loop().create_future()
        self._hush = asyncio.create_task(self._hold_hush(page, ready))
        try:
            await asyncio.wait_for(ready, CALL_SECONDS)
        except BaseException:
            await self._stop_hush()
            raise
        return await self.open(url, shield=shield)

    async def _hold_hush(self, page: dict[str, Any], ready: asyncio.Future[None]) -> None:
        try:
            async with self._session(page["webSocketDebuggerUrl"]) as tab:
                await tab.call("Page.enable")
                await tab.call("Page.addScriptToEvaluateOnNewDocument", {"source": HUSH_JS})
                await tab.call("Runtime.evaluate", {"expression": HUSH_JS})
                if not ready.done():
                    ready.set_result(None)
                async for _message in tab.ws:
                    pass
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError) as error:
            if not ready.done():
                ready.set_exception(ChromeError(f"could not silence the page: {error}"))

    async def _stop_hush(self) -> None:
        hush, self._hush = self._hush, None
        if hush is not None and not hush.done():
            hush.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await hush

    async def go(self, silent: bool, play: bool) -> bool:
        """The twin's turn on screen: the sound the other Chrome had and, when it waited paused, play."""
        await self._stop_hush()
        return bool(await self.evaluate(go_script(silent, play), gesture=True))

    async def pids(self) -> set[int]:
        """Chrome's own processes (the browser's owns its windows), to leave them out of a stash."""
        if not await self.running():
            return set()
        try:
            async with await self._browser() as browser:
                info = await browser.call("SystemInfo.getProcessInfo")
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError):
            return set()
        return {int(p["id"]) for p in info.get("processInfo") or [] if p.get("type") == "browser"}

    async def open(self, url: str, shield: bool = False) -> dict[str, Any]:
        """Open `url` in Atalaya's Chrome at full screen, starting Chrome if needed; then its video.

        With the shield, Chrome starts on a blank page and the shield is in place before the link
        loads, so not one frame of the site's own controls is drawn.
        """
        started = False
        self.rate = 1.0
        shield = shield or always_shielded(url)
        if not await self.running():
            self._start("about:blank" if shield else url)
            started = True
            await self._started()
        page = await self._page()
        if page is None:
            page = await self._json(f"/json/new?{quote('about:blank' if shield else url, safe='')}", method="PUT")
        if shield:
            await self.set_shield(True, page)
        else:
            # Leave the old document covered until navigation replaces it.
            async with self._shield_lock:
                await self._stop_keeper()
                self.shield = False
        async with self._session(page["webSocketDebuggerUrl"]) as tab:
            if shield or not started:
                navigation = await tab.call("Page.navigate", {"url": url})
                if navigation.get("errorText"):
                    raise ChromeError(navigation["errorText"])
                if not shield and not navigation.get("loaderId"):  # same-document navigation
                    await self.set_shield(False, page)
            await tab.call("Page.bringToFront")
        await self._window_fullscreen(page["id"])
        playing = await (self._play_shielded() if shield else self._play_fullscreen())
        return {"url": url, "started": started, "fullscreen": playing, "shield": shield}

    async def _started(self) -> None:
        for _ in range(int(START_SECONDS / 0.5)):
            await asyncio.sleep(0.5)
            if await self.running() and await self._page():
                return
        raise ChromeError("Chrome did not start")

    # --- the shield ------------------------------------------------------------------------------

    async def set_shield(self, on: bool, page: dict[str, Any] | None = None) -> bool:
        """Put the shield on (kept on every new document) or take it off; True when it is as asked."""
        async with self._shield_lock:
            page = page or await self._page()
            if not page:
                raise ChromeError("Chrome has no page open")
            if not on:
                await self._stop_keeper()
                await self.evaluate(SHIELD_OFF_JS)
            elif self._kept != page["id"] or self._keeper is None or self._keeper.done():
                await self._stop_keeper()
                ready = asyncio.get_running_loop().create_future()
                self._keeper = asyncio.create_task(self._keep(page, ready))
                try:
                    await asyncio.wait_for(ready, CALL_SECONDS)
                finally:
                    if ready.cancelled():
                        await self._stop_keeper()
            self.shield = on
            return True

    async def _stop_keeper(self) -> None:
        keeper, self._keeper, self._kept = self._keeper, None, None
        if keeper is not None and not keeper.done():
            keeper.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await keeper

    async def _keep(self, page: dict[str, Any], ready: asyncio.Future[None]) -> None:
        """Hold a connection to the page with the shield's script added to every new document."""
        try:
            async with self._session(page["webSocketDebuggerUrl"]) as tab:
                source = f"{shield_script()};{LAYER_JS};{ads_script(self.skip_ads)}"
                await tab.call("Page.enable")  # without it Chrome does not run the script on new documents
                await tab.call("Page.addScriptToEvaluateOnNewDocument", {"source": source})
                answer = await tab.call("Runtime.evaluate", {"expression": source})
                if answer.get("exceptionDetails"):
                    raise ChromeError(f"the page refused the shield: {answer['exceptionDetails'].get('text')}")
                self._kept = page["id"]
                if not ready.done():
                    ready.set_result(None)
                async for _message in tab.ws:  # events are not asked for: this only waits for it to close
                    pass
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError) as error:
            log.info("the shield lost its page: %s", error)
            if not ready.done():
                ready.set_exception(ChromeError(f"could not put the shield on: {error}"))
        finally:
            if self._kept == page.get("id"):
                self._kept = None

    async def _play_shielded(self) -> bool:
        """Wait for the video and play it; the window is at full screen and the shield shows only it."""
        loop = asyncio.get_running_loop()
        end = loop.time() + VIDEO_WAIT_SECONDS
        while loop.time() < end:
            await asyncio.sleep(1.0)
            try:
                await self.evaluate(GATE_JS)
                if await self.evaluate(_BLOCKED):
                    return False
                if await self.evaluate(
                    "(async () => { const v = window.__atalayaShield?.video?.();"
                    " if (!v?.readyState) return false; await v.play(); return !v.paused; })()",
                    True,
                ):
                    # A site can pause immediately after play() resolves to ask for consent.
                    await asyncio.sleep(FULLSCREEN_SETTLE_SECONDS)
                    return bool(await self.evaluate("window.__atalayaShield?.video?.()?.paused === false"))
            except (TimeoutError, ChromeError, aiohttp.ClientError):
                continue
        log.info("no video showed up on the page")
        return False

    async def seek(self, seconds: int) -> dict[str, Any] | None:
        answer = await self.evaluate(seek_script(seconds), gesture=True)
        if not answer:
            raise ChromeError("no video on this page")
        return answer

    async def speed(self, rate: float) -> dict[str, Any] | None:
        answer = await self.evaluate(speed_script(rate))
        if not answer:
            raise ChromeError("no video on this page")
        self.rate = rate
        return answer

    async def ads(self, skip: bool) -> dict[str, Any] | None:
        """Press YouTube's «Skip» by itself, or not; says whether an ad is on."""
        if not isinstance(skip, bool):
            raise ValueError("skip must be true or false")
        self.skip_ads = skip
        if await self._page() is None:
            return None
        return await self.evaluate(ads_script(skip))

    async def _press_skip(self) -> bool:
        """A real click on «Skip», for a page that ignored the script's."""
        spot = await self.evaluate(_SKIP_SPOT)
        page = await self._page()
        if not spot or page is None:
            return False
        async with self._session(page["webSocketDebuggerUrl"]) as tab:
            for kind in ("mousePressed", "mouseReleased"):
                click = {"type": kind, "x": spot["x"], "y": spot["y"], "button": "left", "clickCount": 1}
                await tab.call("Input.dispatchMouseEvent", click)
        log.info("pressed the ad's skip button")
        return True

    async def layer(self, data: dict[str, Any]) -> bool:
        if isinstance(data, dict) and data.get("view") in ("table", "board"):
            # A board says the video's quality too, raised to the best first.
            with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
                data = {**data, "quality": quality_said(await self.evaluate(quality_script(True)))}
        return bool(await self.evaluate(layer_script(data)))

    async def _window_fullscreen(self, target: str) -> None:
        try:
            async with await self._browser() as browser:
                window = await browser.call("Browser.getWindowForTarget", {"targetId": target})
                bounds = {"windowState": "fullscreen"}
                await browser.call("Browser.setWindowBounds", {"windowId": window["windowId"], "bounds": bounds})
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError) as error:
            log.info("could not put Chrome's window at full screen: %s", error)

    async def snapshot(self) -> str | None:
        """What the screen shows, as a small JPEG in base64, without Atalaya's layer over it: for the AI to read
        the broadcast's own graphics (the teams, the score, the competition). None when nothing is open."""
        page = await self._page()
        if page is None:
            return None
        with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
            if await self.evaluate("!!window.__atalayaLayer && (window.__atalayaLayer({view: 'hide'}), true)"):
                await asyncio.sleep(0.35)  # its fade-out
        async with self._session(page["webSocketDebuggerUrl"]) as tab:
            asked = {"expression": "[innerWidth, innerHeight]", "returnByValue": True}
            size = await tab.call("Runtime.evaluate", asked)
            width, height = (size.get("result") or {}).get("value") or [1280, 720]
            scale = min(1.0, SNAPSHOT_WIDTH / max(1, width))
            for quality in SNAPSHOT_QUALITIES:
                clip = {"x": 0, "y": 0, "width": width, "height": height, "scale": scale}
                shot = await tab.call("Page.captureScreenshot", {"format": "jpeg", "quality": quality, "clip": clip})
                data = str(shot.get("data") or "")
                if data and len(data) <= MAX_SNAPSHOT:
                    return data
                scale *= 0.75
        return None

    async def evaluate(self, script: str, gesture: bool = False) -> Any:
        page = await self._page()
        if page is None:
            raise ChromeError("Chrome has no page open")
        async with self._session(page["webSocketDebuggerUrl"]) as tab:
            params = {"expression": script, "returnByValue": True, "awaitPromise": True, "userGesture": gesture}
            answer = await tab.call("Runtime.evaluate", params)
        if details := answer.get("exceptionDetails"):
            message = (details.get("exception") or {}).get("description") or details.get("text") or "the page refused"
            raise ChromeError(str(message).splitlines()[0][:200])
        return (answer.get("result") or {}).get("value")

    async def _keep_fullscreen(self) -> bool:
        """Put the player at full screen until it stays there (a Chrome just started may refuse or drop it)."""
        for _ in range(FULLSCREEN_TRIES):
            try:
                if await self.evaluate(fullscreen_script(), gesture=True):
                    await asyncio.sleep(FULLSCREEN_SETTLE_SECONDS)
                    if await self.evaluate("!!document.fullscreenElement"):
                        return True
            except (TimeoutError, ChromeError, aiohttp.ClientError):
                pass
            await asyncio.sleep(1.0)
        log.info("the video would not stay at full screen")
        return False

    async def _play_fullscreen(self) -> bool:
        """Wait for the page's video and put its player at full screen (a click's permission, from CDP)."""
        loop = asyncio.get_running_loop()
        end = loop.time() + VIDEO_WAIT_SECONDS
        while loop.time() < end:
            await asyncio.sleep(1.0)
            try:
                await self.evaluate(GATE_JS)
                if await self.evaluate(_BLOCKED) == "offline":
                    return False
                if await self.evaluate(f"!!{_VIDEO} && {_VIDEO}.readyState > 0"):
                    await asyncio.sleep(1.0)  # the site sets up its player around the video
                    return await self._keep_fullscreen()
            except (TimeoutError, ChromeError, aiohttp.ClientError):
                continue  # the page is still navigating
        log.info("no video showed up on the page")
        return False

    async def volume(self, level: int) -> dict[str, Any] | None:
        if type(level) is not int or not 0 <= level <= 100:
            raise ValueError("invalid volume")
        return await self.evaluate(
            f"(() => {{ const v = {_VIDEO}; if (!v) return null; {_SPAN}"
            f" v.volume = {level}/100; return {_STATE}; }})()",
            gesture=True,
        )

    async def media(self, action: str) -> dict[str, Any] | None:
        if action == "fullscreen" and self.shield:
            return {"fullscreen": True}  # the shield already fills the screen with the video alone
        if action == "fullscreen":
            on = await self.evaluate("!!document.fullscreenElement")
            if on:
                await self.evaluate("document.exitFullscreen().then(() => false)", gesture=True)
                return {"fullscreen": False}
            return {"fullscreen": bool(await self.evaluate(fullscreen_script(), gesture=True))}
        return await self.evaluate(media_script(action), gesture=action in ("play_pause", "play", "live"))

    async def state(self) -> dict[str, Any] | None:
        """What Atalaya's Chrome shows: the page's title and address, and its video's state; None when closed."""
        if not await self.running():
            return None
        page = await self._page()
        if page is None:
            return None
        if self.shield and self._kept != page.get("id"):  # another page (a new tab): the shield follows it
            with contextlib.suppress(ChromeError, aiohttp.ClientError, asyncio.TimeoutError):
                await self.set_shield(True, page)
        video = None
        blocked = None
        layer = None
        with contextlib.suppress(ChromeError, aiohttp.ClientError, asyncio.TimeoutError):
            layer = await self.evaluate(SHOWN_JS)
            video = await self.evaluate(media_script("state"))
            if not video or video.get("paused") or not video.get("height"):  # nothing on screen: why
                if await self.evaluate(GATE_JS):
                    log.info("pressed Twitch's «Start watching»")
                blocked = await self.evaluate(_BLOCKED)
                if blocked == "offline":
                    video = None  # a channel not live has no video to drive, nor anything playing
            if video and self.rate != 1.0 and video.get("rate") != self.rate:  # the site put it back
                video = await self.evaluate(speed_script(self.rate))
            ads = await self.evaluate(ads_script(self.skip_ads))  # also installs it on a page not shielded
            if video and isinstance(ads, dict):
                if ads.get("skippable"):  # still there after the script's clicks: a real one
                    await self._press_skip()
                video = {**video, "ad": bool(ads.get("ad"))}
            if video and not video.get("ad"):  # always the best the player offers (an ad has its own)
                video = {**video, "quality": await self.evaluate(quality_script(True))}
        title = "" if self.shield else page.get("title") or ""
        return {
            "title": title,
            "url": page.get("url") or "",
            "video": video,
            "shield": self.shield,
            "blocked": blocked,
            "skip_ads": self.skip_ads,
            "layer": layer if layer in LAYER_BOARDS else None,  # the board on the TV: «Tabla» or «Hoy»
        }

    async def quit(self) -> bool:
        await self._stop_keeper()
        await self._stop_hush()
        self.shield = False
        if not await self.running():
            return False
        try:
            async with await self._browser() as browser:
                await browser.call("Browser.close")
        except (TimeoutError, ChromeError, aiohttp.ClientError):
            pass  # it closes before it answers
        return True


def _used(profile: Path) -> float:
    """When a Chrome last closed on this profile (it writes its Local State then); 0 if never."""
    try:
        return (profile / "Local State").stat().st_mtime
    except OSError:
        return 0.0


class Scout:
    """A Chrome with no window and no sound, signed in like Atalaya's, that shows other moments of a video.

    The server asks it for a frame at a moment of the broadcast on the TV (to read who plays then and
    find where each match starts, live_matches.py) and the TV goes on as it was: it is another browser.
    The shield puts the video alone over the page, and the frame is cut to the picture. It also finds
    the recording of a Twitch channel's live stream, the one with a past to look at. The agent closes it
    when the server stops asking.
    """

    def __init__(self, profile: Path, port: int = SCOUT_PORT) -> None:
        self.chrome = Chrome(profile, port)
        self.chrome.headless = True
        self.url: str | None = None
        self.used = 0.0  # when it was last asked, for the agent to close it

    async def _ready(self, cookies: list[dict[str, Any]] | None) -> None:
        if await self.chrome.running():
            return
        self.url = None
        self.chrome._start("about:blank")  # noqa: SLF001 - the scout is a Chrome of this module
        await self.chrome._started()  # noqa: SLF001
        if cookies:
            with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
                await self.chrome._set_cookies(cookies)  # noqa: SLF001

    async def frame(
        self, url: str, at: float, cookies: list[dict[str, Any]] | None = None, reload: bool = False
    ) -> dict[str, Any]:
        """{at, end, live, jpeg}: the video at `url` at the moment `at`, as a JPEG in base64 (None when it could not
        be drawn); `end` is how far it can go (its length, or the live edge). `reload`: the page is loaded
        again, for the new length of a recording still growing."""
        self.used = asyncio.get_running_loop().time()
        await self._ready(cookies)
        loop = asyncio.get_running_loop()
        end = loop.time() + SCOUT_SEEK_SECONDS
        if self.url != url or reload:
            await self.chrome.open(url, shield=True)
            self.url = url
            end += SCOUT_OPEN_SECONDS  # a first load: an ad may come before the video
        await self.chrome.evaluate(GATE_JS)
        await self.chrome.evaluate(resume_script(max(0.0, float(at))))
        where = None
        ads_end = loop.time() + SCOUT_AD_SECONDS
        while loop.time() < end:
            await asyncio.sleep(0.5)
            with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
                where = await self.chrome.evaluate(AT_JS)
                if where and where.get("ad"):  # waited out: its time and length are not the video's
                    end = max(end, min(loop.time() + 2, ads_end))
                    continue
                if where and where["ready"] and abs(where["time"] - at) < SCOUT_NEAR:
                    break
                if where and where["ready"] and not where["live"] and where["end"] > at:  # after an ad: again
                    await self.chrome.evaluate(resume_script(max(0.0, float(at))))
        else:
            # Not reached: nothing said of the video's length (what played may have been an ad).
            return {"at": at, "end": None, "live": None, "jpeg": None}
        await asyncio.sleep(0.8)  # the frame after the seek is drawn
        jpeg = await self._shot()
        return {"at": round(where["time"], 1), "end": round(where["end"] or 0, 1), "live": where["live"], "jpeg": jpeg}

    async def _shot(self) -> str | None:
        page = await self.chrome._page()  # noqa: SLF001
        box = await self.chrome.evaluate(PICTURE_JS)
        if page is None or not box or box["width"] < 100:  # noqa: PLR2004 - no picture to speak of
            return None
        async with self.chrome._session(page["webSocketDebuggerUrl"]) as tab:  # noqa: SLF001
            clip = {**box, "scale": min(SCOUT_SHOT_WIDTH / box["width"], SCOUT_SHOT_HEIGHT / box["height"])}
            shot = await tab.call(
                "Page.captureScreenshot", {"format": "jpeg", "quality": SCOUT_SHOT_QUALITY, "clip": clip}
            )
        data = str(shot.get("data") or "")
        return data if data and len(data) <= MAX_SNAPSHOT else None

    async def recording(self, channel: str, cookies: list[dict[str, Any]] | None = None) -> str | None:
        """The newest recording of a Twitch channel (its live stream, while it is on): its address, or None
        when the channel keeps none."""
        self.used = asyncio.get_running_loop().time()
        await self._ready(cookies)
        self.url = None
        await self.chrome.evaluate(
            f"location.href = {json.dumps(f'https://www.twitch.tv/{channel}/videos?filter=archives&sort=time')}"
        )
        loop = asyncio.get_running_loop()
        end = loop.time() + SCOUT_SEEK_SECONDS
        while loop.time() < end:
            await asyncio.sleep(1.0)
            with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
                found = await self.chrome.evaluate(RECORDING_JS)
                if found:
                    return f"https://www.twitch.tv{found}"
        return None

    async def close(self) -> None:
        self.url = None
        await self.chrome.quit()
        await self.chrome.close_session()
