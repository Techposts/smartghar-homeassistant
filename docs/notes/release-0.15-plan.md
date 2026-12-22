# Release 0.15 plan and progress (Ravi approved 22 Dec 2026: "go ahead with the release/0.15 branch, finish everything")

Worktree: `~/Projects/smartghar-ha-release015`, branch `release/0.15` (from `origin/main` v0.13.2). Local only:
**no push, no tag, no PR, no install on Ravi's HA** (GitHub Actions are blocked until 1 Jan 2027; HACS catalog request
hacs/default #15664 is open against main, so main must keep passing hassfest and HACS validation).

Test env: `/Volumes/EVM500/.hf-work/venvs/ha-test/bin/python -m pytest -q -p no:cacheprovider` and
`/Volumes/EVM500/.hf-work/venvs/ha-test/bin/ruff check custom_components tests`.

## Steps

| # | Step | State |
|---|---|---|
| 1 | Merge `fix/wyoming-follow-ip-on-voice`, `feat/pixeldisplay`, `chore/chaukhat-brand-icon` | DONE: 319 tests pass, ruff clean |
| 2 | Icon everywhere | DONE: assets/icon.png, icon@2x.png match brand/ byte for byte; assets/icon.svg is the chaukhat mark (c903c96); README and info.md use assets/icon.png. No change needed |
| 3 | DotSync rename (user-facing only) | DONE: 319 tests, ruff clean |
| 4 | PlaySync (kind "bar", product "playsync") | DONE: light, number, select x2, event, sensor, 3 services, protocol section, 369 tests, ruff clean. Wire format invented where the brief is silent: see protocol bar section |
| 5 | Version 0.15.0, one CHANGELOG entry, README device table | DONE: 369 tests, ruff clean |
| 6 | Independent robustness review (voice first, then entity presentation, availability, reconnect, reauth, unload) -> `docs/notes/release-0.15-review.md`; fix only confirmed findings | review done; the 5 majors fixed (V1+V2+V5 4f19b82, C1 f963ca4 + bccd596, V4 39a5670 + b99b9d9, V3 0297a9f), 389 tests; 16 minors and V3b open |

## PlaySync contract (source: `/Volumes/SP_SSD 1TB/IoT Smart Home Devices/02-products/px1-light-game/firmware/HA-AND-APP-BRIEF.md`
and `../v2/LINKING-AND-HA.md` section 2). No firmware exists yet: build against a fake device, mark "unverified on hardware".

- Protocol: add the bar kind to `docs/protocol/v1.md`, additive, gated on `capabilities` like the speaker's schema 1.2.
  State: mode, on, brightness, colour, effect, level, game, players. Commands: set light, set level, alert, timer, zone, buzzer.
- Entities: `light` (new platform: on/off, brightness, RGB colour, effects Rainbow, Comet, Diya, Aurora, Sparkle, Breathe),
  `number` level 0-100, `select` mode (Light, Level, Status bar, Game, Off), `select` buzzer (Off, Low, Normal),
  `event` game (game started, game over with game/winner/score, six, wicket), `sensor` players.
- Services: `smartghar.bar_alert` (pattern, colour, repeat, sound), `smartghar.bar_zone` (zone 1-4, value, colour),
  `smartghar.bar_timer` (seconds).
- HA never starts a game; it only sees that one runs and its events.
- Discovery: `_smartghar._tcp`, same as the hub, AmbiSense and Auvra.
- Strings in English and Hindi. Model names "PlaySync Arcade" / "PlaySync Lite".

## Rules
- Additive only: no existing entity id or unique_id changes.
- Commit after every step (`type(scope): description`), tests and ruff green at each commit.
- Update the State column here at each step.
