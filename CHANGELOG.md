# Changelog

All notable changes to the SmartGhar Home Assistant integration. Versions follow [SemVer](https://semver.org).

## v0.15.0 — PlaySync, DotSync, Auvra voice, pump history, new icon

DotSync and PlaySync are written to their device contracts and have **not run on real hardware yet** (no firmware exists
for either): treat both as unverified. Everything is additive; no existing entity id or unique id changes.

### Added

- **PlaySync (Arcade and Lite), unverified on hardware.** The LED light bar with party games: one device kind `bar`
  (`product=playsync`, standalone, found by the same `_smartghar._tcp` discovery as every other device). It adds the
  integration's first **light** platform (on/off, brightness, RGB colour, the effects Rainbow, Comet, Diya, Aurora, Sparkle,
  Breathe), a **Level** number (0-100, any gauge), a **Mode** select (Light, Level, Status bar, Game, Off; Game is shown but
  cannot be started from Home Assistant), a **Buzzer** select (Off, Low, Normal), a **Game** event entity (game started,
  game over with game, winner and score, six, wicket) and a **Players** sensor. Services `smartghar.bar_alert` (pattern,
  colour, repeat, sound, urgent), `smartghar.bar_zone` (zone 1-4, value, colour) and `smartghar.bar_timer` (seconds). Every
  entity and service is gated on the capabilities the bar lists and reads unavailable while the bar is offline; a refused
  write or command is an error that says why. The device model reads "PlaySync Arcade" or "PlaySync Lite" from what the
  device reports. The contract is in `docs/protocol/v1.md` (section `bar`). English and Hindi (Hindi unreviewed).

- **DotSync (HUB75 64x32 smart display)**: capability-gated brightness, auto brightness, screen, app, rotation,
  theme, message, clear, presence, temperature, humidity, illuminance, fault and status entities, plus touch and dial
  event entities. Services `display_message`, `display_clear`, `display_push`, and an options field that feeds chosen
  HA entities into the display's data slots. See `custom_components/smartghar/DISPLAY_SUPPORT.md`. Written to the draft
  API spec; no firmware exists yet, so none of it has run against a real display.

- **DotSync v3 (lap F1, unverified)**: bus event `smartghar_display_event` from the display's events ring (timer_done,
  work_break, habit_done, reset_press, alarm_ring, countdown_zero); services `display_card`, `display_counter`,
  `display_command`, and `display_push` with trend / delta / level / series / colour and batches of up to 8; sensors for
  each timer, counter and scoreboard app, "App pinned", four service-fault binary sensors, "Last push" and a
  `Touch behaviour` select (both off by default); feed lines take `template=`, `trend=`, `delta=`, `series=`, `level=`,
  `ttl=`, `attr=`, `color=`. Message limit is now 95 bytes (the panel's), duration 1 to 600 s.

- **DotSync (lap F2, unverified)**:
  - Options: pick one of the display's apps and edit its settings. The form is built from the display's `GET /schema`
    (number range, choices, text length, on/off, lists and objects as text), checked here and then sent with the app list
    revision (`PUT /apps/<id>`, one retry on a stale revision). A new firmware setting needs no change here.
  - Eight blueprints, `display-doorbell`, `display-washer-done`, `display-tank-low`, `display-door-open`,
    `display-energy-live`, `display-calendar-next`, `display-now-playing`, `display-show-entity`, with a README. Text is
    cut to Latin letters and the panel's limits before it is sent.
  - Hindi (`hi`) names for the new entities, the six display services and the new options: an unreviewed draft
    (`translations/HI_DRAFT.md`). The display services now have their names and field texts in `strings.json`.

- **Pump history sensors** on each Smart Switch, for hubs whose firmware has pump history (older hubs simply do not get
  them): Pump energy today (kWh, works in the Energy dashboard), Pump runtime today (minutes), Pump starts today,
  Water pumped today (litres, only when the tank's capacity is known), Dry-run stops over the last 7 days, and Last pump
  run (end time, with attributes for how long, kWh, how it started, why it stopped, tank level before and after, and
  litres). The totals go back to zero at the hub's midnight.
- **Time rules on the pump switch.** The pump switch shows in_allowed_hours, next_auto_start, next_topup, time_wait and
  time_rules_paused as attributes when the hub sends them. A run that ended because the allowed hours ended now reads
  "allowed hours ended".
- The history is read once a minute, in one request shared by all the sensors, and only when a switch is paired.
- Hindi names for the new sensors.

- **Press to confirm on the Auvra.** HA now handles the speaker's "hold the dial" requests (HTTP 202) instead of reading
  them as success. A write such as voice on, unmute, Wi-Fi or Away changes raises a notification naming the speaker and
  the action, waits for the press, then sends the same request again with the confirmation; a refusal, expiry or too
  many requests ends the call with a clear message and a retry time. No automatic retries, and entities show only the
  state the speaker reports. Repairs: "refused the address" (the unit answered 421 for the host HA uses) and "keeps
  refusing requests that need a press" (3 refusals in 10 minutes, for example an automation that triggers them).
  Press-class actions need a person at the speaker, so they do not suit unattended automations. English and Hindi.
- **Assist satellite on the Auvra device.** For an Auvra that reports a microphone (`/api/state` `voice.mic`), the
  integration is the Wyoming client (adapted from HA core's Wyoming integration, Apache-2.0, see `NOTICE`): one device
  holds the media player, the satellite, the pipeline and finished-speaking selects, and the voice settings. Timer
  events are forwarded to the unit. Mute is the unit's own microphone mute. Needs `wyoming==1.10.2`.
- **Voice settings**: switches Voice assistant, Microphone mute, Listening tone, Echo cancellation (when the firmware
  has it), Show to stock Wyoming discovery; selects Follow-up, Wake word sensitivity, Listening tone style; number
  Music ducking depth; button Talk (push to talk). Read from `/api/state`, written with `/api/set`.
- **Wake word select.** Choose which wake word the unit listens for (for example Hey Jarvis or Hey Auvra). The options
  come from `voice.wake_words` in `/api/state`, so the list follows the firmware; no select on firmware without it.
- **One device, no auto-delete**: the unit's `wyoming_advertise` is turned off so the stock Wyoming integration stops
  discovering it. If a stock entry already drives the unit, the satellite waits and a Repairs issue offers to remove
  that entry, only after confirmation. Removing the integration or unticking the option turns advertising back on.
- **Voice-ready option** (Options, default on): exposes a curated set to Assist with spoken names (English and Hindi):
  tank level and volume, water used today and this week, last fill, the pump, and the Auvra media player ("speaker",
  "Auvra"). Mute, voice on/off and Talk are explicitly kept away from Assist. A ledger makes unticking restore the
  previous exposure and remove only our aliases.
- TankSync sensors **Water used today**, **Water used this week**, **Last filled** (a local-time phrase such as
  "today at 2:30 PM", so a voice assistant does not read UTC) and an optional **Next water arrival** from times typed
  in Options.
- `translations/hi.json` for the new entities and options.

### Changed

- **The display product is now called DotSync** everywhere you see a name (entities, services, blueprints, device model,
  documents). Nothing under the hood changed: entity ids, unique ids and service names stay as they were, so existing
  automations and dashboards keep working.
- DotSync pairing: a display that asks for it shows a 6-digit code on its panel; the setup form asks for it, and Home
  Assistant asks again if the token is later refused.
- **New icon.** Home Assistant, the README and the catalog show the SmartGhar chaukhat (door frame) mark, the same as the
  website and the shop.

### Fixed

- **Auvra voice:** the stock Wyoming entry now follows the unit to a new IP address instead of staying on the old one.
  Only an entry made for that very unit (its `auvra-xxxx` network name) follows it; a hand-added entry with no network
  name matches only at its address. The display name alone never matches, so two speakers both called "Auvra" no longer
  pause each other or swap one entry's address back and forth.
- **Auvra voice: a dropped link never runs a half-heard command.** If the speaker's voice connection drops while you are
  speaking (or the integration reloads), the run is cancelled instead of handling the cut-off words, the satellite goes
  back to idle instead of staying on "responding", and on unload the speaker is told to stop streaming first.
- **Auvra voice: the satellite now shows when its voice connection is down.** It used to read "idle" while the speaker's
  voice port refused the connection. It now goes unavailable after 30 s without the link (a quick reconnect does not
  flap it). New diagnostic sensor **Voice link** (connectivity, English and Hindi) on the Auvra device. A unit with
  voice switched off still reads unavailable, as before.
- **A refused token no longer stops an Auvra or TankSync entry** (a 0.15 regression from DotSync pairing). Only a device
  that pairs (DotSync) asks to re-authenticate; any other device goes unavailable and keeps retrying, as in v0.13.2.
  To give it a new token, add the unit again with the new token: the existing entry takes it and keeps its entities.
- `services.yaml` could not be read by Home Assistant's YAML loader (four descriptions with an unquoted colon, from lap
  F1), so no service description would have loaded. Quoted, and a test now loads the file with Home Assistant's own loader.
- `display_logic.message_command` docstring said 160 bytes; the limit is 95.

## v0.13.2 — one-tap install

### Changed

- **Install**: the README has My Home Assistant buttons that open this repository in your own Home Assistant, in
  the built-in Marketplace (2026.11 and newer) or in HACS (older versions), so there is no URL to copy.
- **Catalog listing**: no longer limited to India (`country` removed from `hacs.json`). The integration talks to
  devices on the local network and works in any country; SmartGhar devices such as AmbiSense are used worldwide.
- **Minimum Home Assistant version**: 2026.3.0. The integration's own icon (`brand/`) needs 2026.3 or newer; the
  test suite runs on 2026.10.

## v0.13.1 — TankSync Pump Switch: on/off shows at once

### Fixed

- **Pump Switch relay**: the switch entity shows the new state as soon as you turn it on or off, then confirms it
  with the hub within about a second. Before, Home Assistant read the hub straight after the command (still the old
  state) and then waited for the next 30 s poll, so the slider flipped back for several seconds.
- **Pump Switch refresh**: switch state, power and current are read every 2 s (only `/api/switches`, a small reply),
  so changes made on the switch's own button or on the hub page appear in Home Assistant within about 2 s. Tank
  readings keep their 30 s poll.

## v0.13.0 — Auvra media: play_media, announcements, radio, EQ (schema 1.2)

Builds against the additive schema 1.2 of the v1 API (Auvra firmware 0.10.0). Every new feature and entity is
created only when `/api/v1/info` `capabilities` lists it, so an Auvra on 0.9.x (schema 1.1) looks exactly as before.
When the capabilities change (firmware update, a feature turned off), the entry reloads by itself.

### Added

- **media_player**: `play_media` (capability `url_play`; HA media sources such as TTS and local media are resolved to
  an absolute, signed URL), `announce` (capability `announce`; the device restores the music itself; an
  announcement to firmware without it is refused, not played as normal media), `select_source` and radio state
  (`radio`), the media browser with the speaker's favourites (empty until the user adds stations) plus HA media sources,
  including HA's Radio Browser. Favourites play with `radio_play`, everything else with `play_url`
  (http/https, at most 1024 characters; spaces are encoded), and sound modes = EQ presets
  (`eq`).
- **Entities** (capability `eq`): select **Channel** (stereo / left / right / mono) and **EQ preset**, numbers
  **Bass** and **Treble** (±12 dB or the range the device reports), switch **Loudness**.
- **Entities** (when the device exposes them in v1 config): switch **Radio and streams**, numbers **Announcement
  minimum volume** and **Announcement ducking** (the numbers also need capability `announce`).
- Radio artwork: the playing favourite's logo (`station.image_url`, firmware 0.10.0-ui2) is the media image, proxied
  by HA; favourites show their favicon in the media browser.
- **Blueprints**: "TankSync tank full, announce on Auvra" and "Doorbell, chime and announce on Auvra".
- pytest suite (`pytest-homeassistant-custom-component`) for the speaker and the blueprints; `docs/auvra-e2e.md`.

### Fixed

- WebSocket snapshots no longer drop the polled buzzer and switch blocks between polls.

## v0.12.0 — Auvra speaker (media_player, max volume, speaker offset, night mode)

First audio product on the integration: the SmartGhar **Auvra** Wi-Fi speaker streamer. Auvra advertises `product=auvra`, schema 1.1, `topology=standalone`, and one device of the new kind `speaker` (id 1), so every entity below lands on the single "Auvra" device card together with the hub-level entities every SmartGhar hub already gets (uptime, Wi-Fi signal, firmware version, OTA `update` entity, identify, reboot, LED brightness). Requires Auvra firmware **0.8.1+**.

### Added

- **`media_player.<name>`** — new `media_player` platform. Takes the device name (no entity name of its own), device class `speaker`.
  - State: `standby` (display off, still reachable), `idle` (no phone connected), `playing`, `paused`, `buffering` (stall while playing).
  - Features: play / pause / stop / next / previous (relayed to the connected phone; a no-op when nothing is connected), volume set / step (5 %) / mute, turn off (standby) / turn on (wake).
  - Now playing: title, artist, album, position + duration, `app_name` = connected sender, album artwork proxied through HA (`/api/art.jpg`, cache-busted by the firmware's `art_rev`).
  - Attributes: `sender`, `stall`, `art_rev`.
- **`number.<name>_max_volume`** (CONFIG) — volume ceiling, 50–100 %.
- **`number.<name>_speaker_offset`** (CONFIG) — sync trim, −250…+250 ms in 5 ms steps.
- **`switch.<name>_night_mode`** (CONFIG) — the speaker's night mode.
- `hub_model_for_product("auvra")` → model "Auvra" in the device registry.
- `api.py`: `device_command(device_id, cmd)` → `POST /api/v1/devices/<id>/command {"cmd": …}`. Volume, mute and the config knobs reuse the existing flat `PUT /api/v1/devices/<id>` (`update_device`).
- `speaker_logic.py`: pure state-mapping helpers (no Home Assistant imports) covered by `tests/test_speaker_state_map.py`, which runs with plain `python3`.

### Changed

- **LED brightness** slider range is now product-aware: 0–100 on Auvra (its `/api/v1/hub/led` speaks percent), unchanged 0–255 on TankSync / AmbiSense hubs.

### Upgrade notes

- No config migration. TankSync, AmbiSense and Smart Switch entities keep their `unique_id`s and history.
- Auvra is auto-discovered over mDNS (`_smartghar._tcp`) like every other hub; no new config-flow step.

## v0.8.1 — Power source, accurate consumption, reading freshness

- **Power Source sensor** (solar / mains) per tank. A mains/USB transmitter has no battery, so the hub reports it as such; HA now surfaces the source and no longer treats an absent battery as a flat one.
- **Consumption fix** — a hub restart used to count as a full-tank drain, adding phantom litres to the water-consumption total on every reboot. Consumption now only accumulates from genuine live readings, so the total stays honest across power cuts and restarts.
- **New `smartghar.reset_consumption` service** — zero a tank's consumption total (e.g. to clear a previously-inflated number) without removing the entity. Re-seeds the baseline from the current level so the reset itself isn't counted.
- **Reading freshness** — the tank level sensor now exposes `last_reading`, `reading_age_s`, and a `stale` attribute, so dashboards and automations can tell a live reading from a last-known one. The value isn't blanked when stale — you still see the last level, plus when it was read.

## v0.8.0 — Buzzer alerts + sensor health binary sensors

Closes the three-surface-parity gap for the buzzer feature shipped on RX firmware in rx-v2.8.0 (May 2026). HA users can now toggle the hub's audible alerts, change the volume profile, and preview alert patterns directly from Home Assistant — same controls the PWA and the hub's own local web UI already had.

Also adds two long-overdue per-tank binary sensors for sensor health: `sensor_error` (the ultrasonic sensor failed to echo) and `sensor_stuck` (the ultrasonic sensor returns a constant reading regardless of actual water level — typical of a defective JSN-SR04M unit). These give automations a clean signal to surface unhealthy sensors instead of trusting a stuck reading.

Requires hub firmware **rx-v2.8.4+** on the buzzer side. Older firmware silently lacks the `/api/v1/hub/buzzer` endpoint and the buzzer entities will not register (no permanent-unavailable clutter — the integration simply skips them). Sensor_error works from rx-v2.8.0+; sensor_stuck from rx-v2.8.3+.

### Added — buzzer

- **`switch.smartghar_<hub>_buzzer_alerts`** (CONFIG category) — master mute. Off silences every alert except the boot tone (which always plays on power-up — that's intentional and matches the local web UI behavior).
- **`select.smartghar_<hub>_buzzer_volume`** (CONFIG category) — global profile Quiet / Standard / Loud. Applies uniformly to every alert. Per-alert profiles are not exposed by design; per-alert enables live on the hub local web UI under "Advanced" for users who want that granularity.
- **`smartghar.test_buzzer` service** — `{entity_id, event, profile?}`. Plays a single alert pattern bypassing master_enable and quiet hours. Useful for "does the buzzer work" smoke tests + confirming volume choice. Event values map to the firmware `buzzer_event_t` enum (4 = Test, 1 = Critical low, 2 = Overflow, 3 = Sensor offline, 6 = Pair success, 7 = OTA success, 8 = OTA failure).

### Added — sensor health binary sensors

- **`binary_sensor.smartghar_<hub>_tank_<n>_sensor_not_responding`** (PROBLEM device class, DIAGNOSTIC category) — true when the TX is alive but the ultrasonic sensor failed to echo on the last read. The level reading shown is the prior good value, not current.
- **`binary_sensor.smartghar_<hub>_tank_<n>_sensor_stuck`** (PROBLEM device class, DIAGNOSTIC category) — true when the sensor has reported a constant value across 20 wake cycles regardless of actual water level. Symptom of a defective ultrasonic module. Different from `sensor_not_responding`: there the read failed; here it returns plausible but meaningless data.

### Architecture

- `coordinator._async_update_data()` now also fetches `/api/v1/hub/buzzer` each 30s tick. Returns empty dict on older firmware → switch + select skip registration.
- `api.py` gains `get_buzzer / put_buzzer / test_buzzer` methods backed by the `/api/v1/hub/buzzer` REST surface added in rx-v2.8.4.
- `binary_sensor.py` reads `state.sensor_error` / `state.sensor_stuck` from each device's payload in `/api/v1/devices` — already exposed by the hub.

### Deferred to a future release

- **MAC-anchored `unique_id` + `async_migrate_entry`** — punted to v0.8.1. Renaming live unique_ids without a careful migration breaks existing HA entity history (entity_id derives from unique_id), so it deserves a release on its own with proper migration paths for users on rx-v2.7.10+ (MAC available) and pre-v2.7.10 (legacy numeric id).
- **Coordinator entity cleanup** when a device disappears from `/api/v1/devices` — also v0.8.1.
- **Optional "Unpair tank" button** — useful but not on the critical path.

### Upgrade notes

- No config migration. Existing entities preserve their `unique_id` and history.
- Buzzer entities register only when the hub responds to `/api/v1/hub/buzzer` (rx-v2.8.4+). OTA-update the hub first if you want the buzzer controls in HA.
- Sensor health binary sensors register for every tank regardless of firmware version. Pre-v2.8.0 firmware doesn't emit the field, so they read as `Off` permanently — no false positives.

## v0.8.0 plan archive (planned items moved out — see "Deferred" above)

The original v0.8.0 plan included MAC-anchored identity work. After scoping, that work moved to v0.8.1 because safe migration of existing unique_ids needs its own focused release with `async_migrate_entry`. v0.8.0 shipped the smaller, lower-risk subset: buzzer entities + sensor health.

## v0.7.3 — Platform setup hotfix

Critical fix for users installing or updating the integration. Five platform files referenced `DOMAIN` without importing it, which caused `async_setup_entry` to raise `NameError: name 'DOMAIN' is not defined` on first config-entry setup. Affected platforms: `button`, `number`, `text`, `event`, `update` — every TankSync interaction surface other than the read-only `sensor` and `binary_sensor` entities.

### Fixed
- **`NameError: name 'DOMAIN' is not defined`** during platform setup — added the missing `from .const import DOMAIN` line (or appended `DOMAIN` to the existing import) in `button.py`, `number.py`, `text.py`, `event.py`, and `update.py`. Users on v0.7.0–v0.7.2 who saw the integration fail to load any controls (only sensors visible) are unblocked.

### Upgrade notes
- No config migration required — pure import fix, no schema or data changes.
- If your install was stuck partially loaded, fully remove the integration in HA UI and re-add it (zeroconf will re-discover the hub).

## v0.7.2 — Honour `info.stream` contract (gate WS startup + use declared path)

Quiet fix for two bugs against schema 1.1's `info.stream` contract that landed in v0.7.1.

### Fixed
- **Hubs declaring a non-default `info.stream.ws_path`** were ignored — the coordinator hardcoded `/api/v1/stream` instead of reading the path the hub advertised. Future products advertising e.g. `/api/v2/events` would never be followed even though the contract names `ws_path` as the source of truth.
- **Hubs that don't declare `info.stream` at all** (TankSync schema 1.0, or future opt-out-of-push products) still triggered WebSocket connection attempts to `/api/v1/stream`, hitting 404 and retrying forever with exponential backoff capped at 60 s — polluting HA logs with one failed-WS-connect per minute.

### Behavior after this release
- Coordinator reads `info.stream.ws_path` at `start_ws()`. If present + valid → spawns the WS task on that path. If absent → logs "polling-only mode" once and stays on the 30-second polling channel (no log noise, no spam, no retry storms).

## v0.7.1 — Topology-aware device rendering + event frames

Two architectural improvements for cross-product fleet support, plus a cleanup sweep of legacy backwards-compat shims.

### Added — topology rendering
- `device_info.py` with `hub_device_info()` and `subdevice_device_info()` helpers. The subdevice helper reads `info["topology"]` and either returns the hub's `DeviceInfo` verbatim (standalone topology — collapse all sub-device entities onto the hub's HA card) or builds a child `DeviceInfo` with `via_device` (hub topology — each sub-device renders as its own HA device).
- **Net visual effect**: AmbiSense now shows as **one** HA device with all presence entities under it, instead of an "AmbiSense Hub" card plus a synthetic "Presence Sensor" child card. TankSync continues to render hub + per-tank cards as before (hub topology preserved).

### Added — event frames
- WebSocket consumer now handles `event` frame type (single-device-state delta) on top of the existing `snapshot` (full hub+devices state) and `hello` (handshake) frames. Real-time push for lock/gas/etc. state changes fires within <100 ms instead of waiting for the next snapshot.

### Refactored
- Every entity file (`binary_sensor`, `sensor`, `button`, `number`, `update`, `event`, `text`) now uses the two device_info helpers — no more hardcoded `MODEL_HUB` or per-class `DeviceInfo` construction. Removes ~80 lines of duplicated boilerplate.

## v0.7.0 — AmbiSense presence support (cross-product fleet)

The integration is no longer TankSync-only. AmbiSense (radar presence + LED follow-me) on firmware v6.2.0-alpha.2+ is auto-discovered and rendered as a fully native HA device alongside any TankSync hubs on the same network.

This is the first product addition since the integration's scaffold landed; the changes deliberately follow the dispatch-by-`kind` pattern designed for exactly this case, so future products (PowerSync, RidgeSync, etc.) ship as small additive PRs without touching the coordinator or config_flow.

### Added
- **`DEVICE_KIND_PRESENCE = "presence"`** — new device kind for AmbiSense's standalone-hub topology (single ESP32 advertising itself as a hub with one virtual sub-device of `kind: "presence"`).
- **`SmartGharPresenceOccupancy`** binary_sensor — `device_class: occupancy`. Stationary, target_count, nearest_cm, seconds_since_seen ride as `extra_state_attributes` so HA automations can compose conditions like "occupied AND stationary > 5 min" without separate entities.
- **`SmartGharPresenceSensor`** entities — `nearest_cm` (distance, cm), `target_count`, `seconds_since_seen` (diagnostic, duration), `rssi_dbm` (diagnostic, signal_strength, disabled by default). nearest_cm normalizes the firmware's -1 sentinel (vacant) to None so HA renders "Unknown" instead of "-1 cm".
- **`hub_model_for_product()`** dispatcher in `const.py` — picks the device-registry model string from `info["product"]`. AmbiSense → "AmbiSense Hub", TankSync → "TankSync Hub", unknown → "SmartGhar Hub".
- New translation keys: `occupancy`, `presence_nearest`, `presence_target_count`, `presence_seconds_since_seen`, `presence_rssi`.

### Multi-device
- Two AmbiSense units on one network → two HA devices, two sets of entities, zero collisions. `hub_id` (derived from MAC) is the integration's primary key.
- AmbiSense + TankSync co-existing → both render correctly with their respective product labels, both fully functional.

### Backward compatibility
- No breaking changes for TankSync. The `MODEL_HUB` constant is preserved as an alias to `MODEL_HUB_TANKSYNC`. Existing entity unique_ids and device identifiers are untouched.
- Older AmbiSense firmware (no `product` field in `/api/v1/info`) falls back to the TankSync label — degrades gracefully but you'll want to update firmware to v6.2.0-alpha.2+ for the full presence experience.

### Fixed
- **`hacs.json` invalid keys**: dropped `iot_class`, `documentation`, `issue_tracker`, `_iot_class_note` from `hacs.json` — those belong in `manifest.json` (where they already correctly are). Pre-existing config issue surfaced by the HACS GitHub Action upgrade; HACS validation now passes the `hacsjson` check.

### Spec reference
- [SmartGhar protocol v1.0](https://github.com/Techposts/AmbiSense/blob/v6-idf-rewrite/docs/SMARTGHAR-PROTOCOL.md) — wire contract, device-kind taxonomy, entity-builder template, "adding a new product" checklist.

## v0.6.1 — Hub address: prefer IP over `.local` hostname

Critical fix for users on HAOS-in-Proxmox, Docker bridge networking, and other setups where `.local` hostname resolution is unreliable.

### Fixed
- **Connection failures with `MDNS lookup failed` / `Timeout while contacting DNS servers`**: zeroconf-discovered hubs now have their **IP address** stored as the host, not the `.local` hostname. aiohttp's per-request OS resolver was timing out for `.local` names in environments like HAOS-on-Proxmox; storing the IP avoids the resolution path entirely.

### Why we changed the v0.3.1 approach
v0.3.1 stored the hostname for "DHCP resilience" — the idea being that if the IP rotates, the OS resolver follows the hostname. In practice, the OS resolver path for `.local` is brittle on common HA install topologies. **DHCP resilience is now achieved a different way**: zeroconf re-discovery fires automatically when the hub re-broadcasts (boot, WiFi reconnect, or periodic mDNS announce — typically within 1 hour). The existing `_abort_if_unique_id_configured(updates={CONF_HOST: ...})` line auto-updates the stored IP without any user action.

### For existing installs that hit this bug
If your hub is unreachable with the `MDNS lookup failed` error:
1. Delete the SmartGhar integration from `Settings → Devices & Services`
2. Restart Home Assistant
3. Re-add via auto-discovery, OR manually with the hub's IP address (e.g. `192.168.0.30`)

The new install will store the IP. DHCP changes update transparently going forward.

## v0.6.0 — Energy dashboard, refill_marker service, automation blueprints

Three additions, all globally relevant: cumulative water consumption sensor that slots into HA's native Energy dashboard, a `refill_marker` service for manual tanker logging, and two automation blueprints for one-click setup of the most-asked alerts.

### Added
- **`sensor.tank_<n>_water_consumed`** per tank — cumulative litres consumed, with `device_class: water` + `state_class: total_increasing`. Slots into HA's Energy dashboard (Settings → Energy → Water consumption → add SmartGhar tank). Persists across HA restarts via `RestoreSensor`.
- **`smartghar.refill_marker` service** — manually log a refill event (volume, source, cost, free-form note). Fires a `smartghar_refill_marker` HA event for automations to act on. Useful when the integration's auto-detection misses fast fills, or when you want to record metadata like vendor/cost.
- **Blueprint: low-water-alert** — one-click "notify when tank below X%" automation, with cooldown to prevent spam.
- **Blueprint: refill-confirmation** — one-click notification when a tank's `fill_complete` event fires.

### Why this matters globally
- **Energy dashboard** — for off-grid (well + storage tank), RV/boat, agricultural, drought-sensitive areas, and sustainability-conscious users. Most water-tank integrations can't do this because they lack continuous metering data; the SmartGhar protocol's `level_pct` + `capacity_l` lets us derive consumption.
- **Blueprints** — newcomers who don't yet write YAML automations get the most-common alerts in one click.

### Algorithm note (consumption sensor)
On each coordinator tick, compares current level to last seen. If level dropped beyond a 0.5% noise floor, accumulates the drained volume into the running total. Fills (level rising) reset the baseline without incrementing. Tiny sub-floor drains accumulate across ticks until they cross the floor, so real consumption isn't lost.

## v0.5.0 — Identify buttons, reboot, diagnostic tuning, copy fixes

Adds the entities power-users actually want: identify buttons (find a hub or tank physically), a reboot button, and diagnostic-category power-tuning numbers. Plus shorter, friendlier zeroconf form copy.

### Added
- **`button` per hub**: Identify (blinks the hub's status LED for ~1.5s) — `device_class: identify`
- **`button` per hub**: Reboot — `device_class: restart`, diagnostic category. Hub unreachable for ~30s.
- **`button` per tank**: Identify (blinks the tank's specific LED) — useful for kits with multiple tanks. Requires hub strip ≥8 LEDs.
- **`number` per tank** (diagnostic): TX sleep interval (60–3600 s) — battery vs. freshness tradeoff
- **`number` per tank** (diagnostic): TX samples per wake (1–10) — readings averaged per cycle
- **`number` per tank** (diagnostic): LoRa TX power (1–22 dBm) — range vs. battery
- API client methods: `identify_hub()`, `identify_device(id)`, `reboot_hub()`

### Changed
- **Zeroconf confirmation form**: dropped MAC/DHCP technical narrative. Just shows "Add this hub to Home Assistant?" — clean, friendly UX.
- **Manual entry form**: tightened copy. Shorter, less wordy.

### Requires
- Hub firmware **rx-v2.7.0 Phase 1.4** (adds `POST /api/v1/hub/identify`, `POST /api/v1/devices/<id>/identify`, `POST /api/v1/hub/reboot`).
- Older firmware: identify/reboot buttons silently no-op or fail; the rest of the integration is unaffected.

### Design decision
- **No native `smartghar-lovelace` custom card planned.** The community [`lovelace-fluid-level-background-card`](https://github.com/swingerman/lovelace-fluid-level-background-card) paired with our `tank-silhouette.svg` covers the visual need today. Building our own custom card is a v1.0+ revisit, gated on (1) PowerSync shipping so we can design a multi-product visual language, or (2) credible user demand for a unified branded card. See `docs/lovelace-beautification.md`.

## v0.4.0 — `update` entity, water volume, Lovelace beautification

Beautification + UX polish release. Adds HA-native firmware update UX, the missing computed sensors that fluid-level cards need, and a comprehensive guide to making tanks *look* great in dashboards.

### Added
- **`update` platform per hub** — firmware updates now show in HA's sidebar Updates section with native Install button, version tracking, and release notes (replaces / complements the `binary_sensor` for OTA-available)
- **`sensor.tank_<n>_water_volume`** (litres) — computed from `capacity_l × level_pct / 100`. Fills the gap visual cards expect and lets users display "X / Y litres" alongside the percentage
- **`tank-silhouette.svg`** in `assets/` — clean cylindrical overhead-tank shape users drop into `/config/www/` to use as a transparent background for fluid-level cards
- **`docs/lovelace-beautification.md`** — comprehensive recipes for the wavy-water-fill look (`lovelace-fluid-level-background-card`), Mushroom status badges, history graphs, multi-tank auto-discovery, plus a combined dashboard example
- API client: `trigger_ota_install()` for the new update entity's Install button

### Changed
- `level_pct` sensor now uses `suggested_display_precision=0` (no fractional percentages clutter)
- LoRa signal sensor gets a `mdi:signal` icon for clarity in entity lists

### Future direction
- **v0.5.0+**: native `smartghar-lovelace` custom card with brand-consistent capsule visualisation (separate repo: `smartghar-lovelace`). Until then, the community fluid-level card paired with our tank silhouette gives the same visual.

## v0.3.1 — DHCP resilience, broken-icon fix, LoRa-signal default-visible

Polish release fixing the things users hit on first install of v0.3.0.

### Fixed
- **Broken icon image** in HACS / GitHub README: switched from relative `assets/icon.svg` to absolute `raw.githubusercontent.com` PNG URLs so HACS's README rendering can resolve the image.
- **DHCP resilience**: zeroconf flow now stores the mDNS **hostname** (`tanksync-XXXX.local`) instead of the resolved IP. The hostname is MAC-derived and stable across DHCP lease renewals — IP changes are now handled transparently by the OS resolver at request time. Manual entries can also use either IP or hostname.
- **`{name}` placeholder substitution**: the zeroconf confirmation form was showing literal `{name}` instead of the discovered hub's name. Form copy rewritten to drop the brittle placeholder and use the more reliable `{host}`, plus added explicit reassurance that DHCP changes are OK.
- **Service-instance name decoding**: `\032` escape sequences (encoded spaces in mDNS instance names) are now properly decoded back to spaces.

### Changed
- **LoRa signal sensor visible by default** per tank — the most useful diagnostic for "is my TX still in range?". Was hidden in v0.3.0; flipped to visible.

### Migration
Existing v0.3.0 installs that stored an IP will continue to work (HA tries the stored host as-is). When zeroconf re-fires after the update, the hostname will replace the stored IP automatically. To force-update immediately, remove and re-add the hub.

## v0.3.0 — Real-time push, event entities, OTA-available indicator

**`iot_class` flips from `local_polling` to `local_push`** — the integration now subscribes to the hub's `/api/v1/stream` WebSocket and receives state updates every ~3 seconds. If the WS connection drops, it falls back to 30s polling and reconnects with exponential backoff. Polling stays as the safety net for static-ish fields (hub_id, fw_version, etc.) that aren't in WS snapshots.

### Added
- **WebSocket consumer** (`api.py::connect_ws`, `coordinator.py::_ws_runner`) — long-lived background task subscribed to `/api/v1/stream`
- **`binary_sensor` per hub**: `firmware update available` (device_class: update)
- **`event` entity per tank**: `fill_complete` — fires when a tank's level rises ≥5% between coordinator ticks
- **`diagnostics.py`** — Download diagnostics from Settings → Devices & Services → SmartGhar (redacts hub_id, host, token)
- Brand icon in `assets/` (SVG + PNG @256/@512) — adapted from the SmartGhar marketing favicon

### Changed
- Coordinator merges WS dynamic fields (`uptime_s`, `wifi_rssi`, `ota_available`) onto the polled `/info` envelope so static fields survive across WS frames
- `iot_class` updated everywhere (`manifest.json`, `hacs.json`)

### Requirements
- Hub firmware **rx-v2.7.0 Phase 1.3** (`CONFIG_HTTPD_WS_SUPPORT=y` + `/api/v1/stream` WebSocket)
- Older firmware silently falls back to polling-only — WS task fails to connect and just retries quietly

## v0.2.0 — Bidirectional control

Adds editable entities so HA users can control + configure the hub without leaving Home Assistant.

### Added
- **`text` entity per tank**: editable tank name (propagates to PWA via existing config-sync)
- **`number` entity per tank**: editable tank capacity (litres)
- **`number` entity per hub**: LED strip brightness slider (0–255)
- **`button` entity per hub**: trigger an on-demand OTA manifest check
- API client: `update_device`, `get_led`, `put_led`, `trigger_ota_check`
- Coordinator now also polls `/api/v1/hub/led` (non-fatal if endpoint missing)

### Requirements
- Hub firmware **rx-v2.7.0 Phase 1.2** (adds `PUT /api/v1/devices/<id>`, `GET/PUT /api/v1/hub/led`, `POST /api/v1/hub/ota/check`)

## v0.1.0 — Polling MVP

First functional release. Read-only sensors via 30-second polling.

### Added
- HTTP client (`api.py`) using HA's shared aiohttp session
- `DataUpdateCoordinator` polling `/api/v1/info` + `/api/v1/devices`
- Config flow probes hub `/info`, captures `hub_id` for unique-id stability
- Multi-hub native via HA's per-config-entry coordinators
- Device hierarchy: hub = primary device, each tank = sub-device via_device-linked
- Sensors per hub: uptime, wifi_rssi, firmware_version (off by default in registry)
- Sensors per tank: level (%), TX battery voltage, LoRa rssi, connection state
- English translations + entity strings catalog
- `iot_class`: `local_polling`

### Requirements
- Hub firmware **rx-v2.7.0 Phase 1.1** (adds mDNS `_smartghar._tcp` service + `/api/v1/info` + `/api/v1/devices`)

## v0.0.1 — Repository scaffold (2026-05-01)

- HACS-compliant directory structure
- Empty Python integration skeleton with config_flow + zeroconf hooks
- Protocol v1 spec published in `docs/protocol/v1.md`
- Multi-hub UX guide
- CI: HACS validation + hassfest workflow
- MIT-licensed code, Apache-2.0 protocol spec
