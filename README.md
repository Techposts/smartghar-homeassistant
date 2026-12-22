<p align="center"><img src="https://raw.githubusercontent.com/Techposts/smartghar-homeassistant/main/assets/icon.png" alt="SmartGhar" width="128" height="128"/></p>

# SmartGhar — Home Assistant Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-0.15.0-blue.svg)](CHANGELOG.md)

Local-first Home Assistant integration for the [SmartGhar](https://smartghar.org) IoT product family — **TankSync** (water-tank monitoring), **[AmbiSense](https://github.com/Techposts/AmbiSense)** (radar presence + LED follow-me lighting) **Auvra** (Wi-Fi speaker streamer), **DotSync** (64x32 LED smart display) and **PlaySync** (LED light bar and party games; Arcade and Lite), with **PowerSync** (energy), **RidgeSync** (fingerprint locks), and other products on the roadmap. One integration, every Techposts device on your network auto-discovers.

> **📚 [Read the Wiki →](https://github.com/Techposts/smartghar-homeassistant/wiki)** — full documentation lives there: installation, entities reference, Energy dashboard setup, multi-hub guides, troubleshooting, FAQ.

---

## Why this exists

Most consumer IoT integrations require a vendor cloud account, OAuth dance, and outbound internet from your Home Assistant install. SmartGhar is built differently:

- 🏠 **Local-first.** HA talks to your hub directly over your home network. No cloud account required. Never reaches our cloud.
- ⚡ **Real-time.** WebSocket push delivers state changes within ~3 seconds, not 30s polling.
- ↔️ **Bidirectional.** Read state *and* edit configuration (rename tanks, change capacity, control LEDs, trigger OTA, etc.) — edits propagate to the SmartGhar PWA via the existing config-sync pipeline.
- 🏘️ **Multi-hub native.** Each hub auto-discovers and gets its own HA device.
- 📖 **Open protocol.** The [HTTP/WebSocket spec](docs/protocol/v1.md) is Apache-2.0. Anyone can write a third-party client.
- 💧 **HA Energy dashboard.** Cumulative water-consumption sensor with `device_class: water` slots into HA's native water-tracking UI.

## Quick install

**Home Assistant 2026.11 or newer** (SmartGhar from the built-in Marketplace):

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Techposts&repository=smartghar-homeassistant&category=integration)

**Home Assistant 2026.3 to 2026.10** (with HACS installed):

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Techposts&repository=smartghar-homeassistant&category=integration)

1. Tap the button for your version. It opens your own Home Assistant with this repository filled in.
2. Select **Install** (Marketplace) or **Download** and restart Home Assistant (HACS).
3. SmartGhar devices on your network are discovered automatically: select **Configure** on the discovered device
   (or Settings → Devices & Services → Add Integration → SmartGhar).

Without a button: add `https://github.com/Techposts/smartghar-homeassistant` as a custom repository, category
**Integration**, in the Marketplace or in HACS.

Needs Home Assistant 2026.3 or newer.

For details + troubleshooting, see the **[Installation page in the wiki →](https://github.com/Techposts/smartghar-homeassistant/wiki/Installation)**.

## Supported devices (v0.15.0)

| Device | Kind | State |
|---|---|---|
| TankSync hub, tanks, Pump Switch | `tank`, `switch` | in use |
| AmbiSense | `presence` | in use |
| Auvra speaker, with voice | `speaker` | in use |
| DotSync (64x32 LED display) | `display` | unverified on hardware |
| PlaySync Arcade and Lite (LED bar, games) | `bar` | unverified on hardware |


### TankSync
- Real-time push via WebSocket against hub firmware **rx-v2.7.0+**
- Energy dashboard cumulative consumption sensor
- Bidirectional control: rename, capacity, LED, OTA, identify, reboot
- Per-tank entities for level, voltage, LoRa signal, connection state, water volume, water consumed
- HA-native `update` entity for firmware OTA
- 2 automation blueprints (low-water-alert, refill-confirmation) — install in one click (DotSync has 8 more, below)
- `smartghar.refill_marker` service for manual fill logging
- **NEW v0.8.0 — Buzzer alerts** (requires hub firmware **rx-v2.8.4+**): `switch.<hub>_buzzer_alerts` master enable, `select.<hub>_buzzer_volume` (Quiet / Standard / Loud), `smartghar.test_buzzer` service for previewing alert patterns
- **NEW v0.8.0 — Sensor health binary sensors** (per tank, diagnostic): `binary_sensor.<hub>_tank_<n>_sensor_not_responding` (rx-v2.8.0+) and `binary_sensor.<hub>_tank_<n>_sensor_stuck` (rx-v2.8.3+) — clean automation surfaces for unhealthy ultrasonic sensors

### AmbiSense (added v0.7.0)
- Auto-discovery against AmbiSense firmware **v6.2.0-alpha.2+**
- `binary_sensor: occupancy` with stationary, target_count, nearest_cm, seconds_since_seen as attributes
- `sensor: distance` (cm), `target_count`, `seconds_since_seen` (diagnostic), `rssi_dbm` (diagnostic)
- Hub model dispatch — AmbiSense devices show as "AmbiSense Hub", TankSync as "TankSync Hub"
- Multi-device safe: 5 AmbiSense units = 5 distinct HA devices, no entity-id collisions

### Auvra — Wi-Fi speaker streamer (added v0.12.0)
- Auto-discovery against Auvra firmware **0.8.1+** (`product=auvra`, standalone topology, one `speaker` device)
- `media_player` entity named after the speaker: play / pause / stop / next / previous (relayed to the connected phone), volume set / step / mute, turn off = standby, turn on = wake; states `standby` / `idle` / `playing` / `paused` / `buffering`
- Now playing: title, artist, album, position, duration, sender name as `app_name`, album artwork proxied through HA
- Config entities: `number: max_volume` (50–100 %), `number: speaker_offset` (−250…+250 ms sync trim), `switch: night_mode`
- Shares the hub-level entities (uptime, Wi-Fi signal, firmware `update`, identify = speaker-check chime, reboot, LED brightness 0–100)

For the full entity catalogue, see **[Entities Reference →](https://github.com/Techposts/smartghar-homeassistant/wiki/Entities-Reference)**.

### Voice (Auvra with a microphone, added in the next release)

The speaker's voice assistant is part of the same Auvra device (no second Wyoming device). Settings (follow-up, wake
sensitivity, listening tone, ducking, microphone mute) are entities; push to talk is the **Talk** button.
**Options > Voice-ready** (on by default) lets Assist answer "what is the main tank level?", "when was the tank last
filled?" and "pause the speaker"; untick it to undo. If HA still has a stock Wyoming entry for the unit, a Repairs
item offers to remove it. Design: `docs/design/AUVRA_VOICE_IN_HA.md`.

### DotSync (64x32 LED panel, unverified on hardware)

Entities, a message box, services (`display_message`, `display_push`, `display_card`, `display_counter`,
`display_command`, `display_clear`), bus events from the display's events ring, data feeds and, in the options, the
settings of any app generated from the display's own `GET /schema`. Eight ready-made automations are in
`blueprints/automation/smartghar/display-*.yaml` (doorbell, washer done, tank low, door open too long, live power, next
calendar event, now playing, show any entity); see the README in that folder. Hindi names are an unreviewed draft. No
display firmware has run against this integration yet: `custom_components/smartghar/DISPLAY_SUPPORT.md` lists what the
tests cover and what is untested.

### PlaySync (LED light bar and party games, unverified on hardware)

Arcade (buttons) and Lite (pod) are one device kind, found by the same discovery as the others. Entities: a **light**
(on/off, brightness, colour, effects), **Level** (0-100 gauge), **Mode** (Light, Level, Status bar, Game, Off), **Buzzer**,
a **Game** event (started, over with winner and score, six, wicket) and a **Players** sensor. Services
`smartghar.bar_alert`, `smartghar.bar_zone`, `smartghar.bar_timer`. Home Assistant never starts a game; it sees that one
runs and its events. Written to the contract in `docs/protocol/v1.md` (section `bar`); no PlaySync firmware has run
against this integration yet.

### Actions that need a press on the speaker

A few changes on the speaker only happen when someone is at the unit: turning the voice assistant on, turning the
microphone back on (unmute), push to talk, changing Wi-Fi networks or Away settings, the extra host name, firmware
packages and a factory reset. The speaker answers the request with "confirm on the device" instead of doing it.

- When you switch one of these from the dashboard, a notification appears ("Hold the dial on <speaker> for 2 seconds to
  ..."). Hold the dial for 2 seconds. The service call waits (up to about 35 seconds), then finishes. If nobody
  confirms in time, or the speaker declines, the call fails with a clear message and nothing changes. The switch shows
  the state the speaker reports, never a guess.
- **These actions are not suitable for unattended automations.** They need a person at the speaker to hold the dial, by
  design, and HA never retries one by itself. After a refusal the speaker will not ask again for a few minutes, and it
  refuses after 3 requests per address in 10 minutes. If an automation keeps hitting that limit, Repairs shows "keeps
  refusing requests that need a press": remove those steps from the automation, or run them yourself at the speaker.
- If the speaker refuses the address HA uses (it only answers its IP address or its `.local` name), Repairs shows
  "refused the address": add the integration again using the IP address or the `.local` name.

## Cross-product protocol

All Techposts IoT products implement the same wire contract documented in the [SmartGhar protocol spec](https://github.com/Techposts/AmbiSense/blob/v6-idf-rewrite/docs/SMARTGHAR-PROTOCOL.md). Adding a new product (RidgeSync, etc.) to this integration is a small additive PR — new `DEVICE_KIND_*`, new entity classes, new dispatch case. No coordinator or config_flow changes.

## Native Lovelace card — explicit non-goal

A native custom Lovelace card is **not on the roadmap**. The community [`lovelace-fluid-level-background-card`](https://github.com/swingerman/lovelace-fluid-level-background-card) paired with our [`assets/tank-silhouette.svg`](assets/tank-silhouette.svg) covers the wavy-water tank look — see [Lovelace Beautification →](https://github.com/Techposts/smartghar-homeassistant/wiki/Lovelace-Beautification) in the wiki for the setup recipe.

## Project structure

```
smartghar-homeassistant/
├── custom_components/smartghar/   # The HA integration (Python)
├── blueprints/automation/         # Pre-built HA automations
├── docs/
│   ├── GUIDE.md                   # Mirror of wiki for in-repo readers
│   ├── protocol/v1.md             # Apache-2.0 HTTP/WS API spec
│   ├── installation.md, multi-hub.md, lovelace-beautification.md, examples/
└── .github/workflows/             # HACS + hassfest validation
```

The wiki has the richer browsing UX; `docs/` mirrors most of it for in-repo readers.

## Related repos

- [TankSync cloud](https://github.com/Techposts/tanksync-cloud) — private (PWA + server + active firmware)
- [LoRa-Water-Tank-Monitor](https://github.com/Techposts/LoRa-Water-Tank-Monitor) — public open-core firmware reference

## Contributing

See **[Contributing →](https://github.com/Techposts/smartghar-homeassistant/wiki/Contributing)** in the wiki, or [CONTRIBUTING.md](CONTRIBUTING.md).

The protocol spec is intentionally public so anyone can build third-party clients. Versioned, documented breaking changes only.

## License

| Layer | License |
|---|---|
| Code (`custom_components/smartghar/*`, blueprints, services) | [MIT](LICENSE) |
| Protocol spec (`docs/protocol/`) | Apache-2.0 |
