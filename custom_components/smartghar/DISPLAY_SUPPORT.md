# PixelDisplay support (branch feat/pixeldisplay; lap F1 and F2 additions at the end)

Everything here is written to `DISPLAY_API_SPEC.md` draft 2 (PixelDisplay repo, `hardware/modular/`). **No display
firmware exists yet, so all of it is unverified on hardware.** The tests mock the HTTP layer with payloads built from the
spec, not captured from a unit.

## What exists

- `const.py`: `DEVICE_KIND_DISPLAY`, `MODEL_HUB_PIXELDISPLAY`, `hub_model_for_product("pixeldisplay")`, `VOICE_PRODUCTS`,
  `CONF_DISPLAY_FEEDS`.
- `coordinator.py`: the `voice` block is read from `/api/state` for `auvra` and `pixeldisplay`. Voice entities and the
  satellite are untouched (same block shape; not exercised for a display).
- `display_logic.py`: pure helpers (capabilities, state reads, app/theme options, touch/dial mapping, message and push
  payloads, feed-line parser). No HA imports.
- `display_entity.py`: `SmartGharDisplayEntity` base (`_put`, `_command`) and `display_ids_with(coordinator, cap, ...)`.
- `display_feed.py`: pushes mapped HA entities into data slots (on change, at most 1 per slot per 5 s, refresh every
  ttl/2 = 300 s, full re-push when the display comes back) and registers the three services.
- `api.py`: `push`, `get_apps`, `put_apps`, `get_themes`, `put_theme`, `put_asset`.
- Options flow (display only; lap F2 adds the app-settings step below): one multi-line field, `slot = entity_id | label | unit | icon` per line, stored as a list in
  `entry.options["display_feeds"]`.
- Services: `smartghar.display_message`, `display_clear`, `display_push` (target: any entity of the display).
- English strings and Hindi names for the entities; Hindi for the new options text.
- Hub LED brightness number is not created for a display (it is Auvra/TankSync-specific).
- Tests: `tests/test_display_logic.py` (pure), `tests/test_display_entities.py` (HA, mocked HTTP).

## Entity table (unique_id `smartghar_{hub_id}_display_1_{key}`)

| Entity | Platform | key | Needs capability (+ key) | Default |
|---|---|---|---|---|
| Brightness 1..100 % | number | brightness | `display` | on |
| Seconds per app | number | dwell_s | `display_apps` + config.dwell_s | disabled, config |
| Panel sleep after (min) | number | sleep_after_min | `display` + config.sleep_after_min | disabled, config |
| Temperature offset | number | temp_offset | `temperature` + config.temp_offset_c | disabled, config |
| Screen | switch | screen | `display` | on |
| Auto brightness | switch | brightness_auto | `display` | on |
| Rotate apps | switch | rotate | `display_apps` + config.rotate | on, config |
| Touch controls the panel | switch | touch_actions | `touch` + config.touch_actions | on, config |
| App | select | app | `display_apps` | on |
| Theme | select | theme | `display_apps` + themes listed in config/state | disabled, config |
| Message | text | message | `display_message` | on |
| Clear message | button | clear | `display_message` | on |
| Presence | binary_sensor | presence | `presence` + state.occupied/presence is a bool | on |
| Fault | binary_sensor | fault | `display` | diagnostic |
| Clock not set | binary_sensor | time_valid | `display` + state.time_valid | diagnostic |
| Temperature, Humidity, Illuminance | sensor | temperature, humidity, illuminance | own capability + state key | on |
| Presence distance | sensor | presence_nearest | `presence` + state.presence_nearest_cm | diagnostic |
| Status icon | sensor | status_icon | `display` | diagnostic |
| Touch (left/centre/right tap/hold) | event | touch | `touch` | on |
| Dial (cw, ccw, press, long_press) | event | dial | `dial` | on |

Hub-level entities (firmware update, Wi-Fi, uptime, identify, reboot, OTA check) come from the existing code unchanged.
Events fire when `state.last_input.seq` changes in a WebSocket `event` delta; the seq present at HA start is not replayed.

## Stubbed or not done

- **Themes list**: `get_themes()` exists but is not polled. The Theme select needs `themes` in the device's config or
  state, and is absent otherwise.
- **Apps editor** (`get_apps`/`put_apps` with the `rev` rule) and **asset upload** (`put_asset`): API calls only, no
  entity, service or UI.
- **Select "App"**: current option is `state.app`; "rotation" writes `app: ""`. `hold_s` is not exposed.
- **Presence key**: reads `occupied`, else `presence` (spec Q10 open). `SmartGharPresenceOccupancy` is not reused.
- **Voice**: assumed to work unchanged for a display (not read line by line; `voice_logic` alias "Auvra" untouched).
- **Time push** (`set_time` command) and **frame streaming** are not implemented.
- **Feed mapping UI** is a text field, not an entity picker. A feed whose entity is unknown/unavailable is skipped.
- `PROTOCOL_VERSION` not bumped. Hindi strings were written without a native review.
- Local checks only: `ruff check` and `pytest` (HA venv `/Volumes/EVM500/.hf-work/venvs/ha-test`). No CI run, no
  hassfest, nothing pushed.

## Lap F1 (19 Dec 2026): the v3 firmware API

Written to the firmware's `DISPLAY_API_SPEC.md` ("v3 additions", labs B2a to F1) and its `schema/pd_schema.json`. Fixtures:
the events ring literal is the real output of the firmware host test (`test_events.c`); every other v3 shape
(timers, counters, scores, pinned, fault, `/apps`, card replies) is HAND-MADE from the firmware source and has never come
from a running unit. Nothing here ran against a real display or a real Home Assistant.

### New in HA

| What | Where |
|---|---|
| Bus event `smartghar_display_event` `{entry_id, hub_id, display_id, type, app, seq, ts}`; `type` = timer_done, work_break, habit_done, reset_press, alarm_ring, countdown_zero; `ts` = the display's seconds since boot | `display_events.py`, `display_logic.new_events` |
| `smartghar.display_card` (PUT /cards/<id>, reads `rev` from GET /apps, one retry on 409 stale_rev) | `display_feed.py` |
| `smartghar.display_counter` (inc, dec, set, reset) | `display_feed.py` |
| `smartghar.display_command` (any command of the schema; the display validates values) | `display_feed.py` |
| `smartghar.display_push` now with trend, delta, level, series, color, and `items` (batch, up to 8, all or nothing) | `display_feed.py` |
| Sensors: `Timer <app>` (idle/running/paused/done; attributes remaining_s, duration_s, done_seq), `Counter <app>`, `Score <app>` ("3 - 2"); added when the app appears in state, unavailable when it leaves | `sensor.py` |
| Binary sensors: `App pinned` (attribute app), `Service key problem`, `Service limit reached`, `Service reply unreadable`, `Device app data problem` (state.fault codes data_key, data_quota, data_parse, device_data; diagnostic) | `binary_sensor.py` |
| Sensor `Last push (display uptime)` (state.push_seen_ts, diagnostic, OFF by default) | `sensor.py` |
| Select `Touch behaviour` (config.touch_model apps / classic; entity_category config, OFF by default) | `select.py` |
| Feed line extras: `slot = entity | label | unit | icon | template=hero | trend=auto | delta=auto | series=<attr> | level=<attr> | ttl=<s> | attr=<attr> | color=<c>` | `display_logic.parse_feed_slots`, `display_feed.py` |
| Limits aligned with the firmware: message 95 bytes, duration 1 to 600 s, push ttl 1 to 604800 (HA default 600, feed floor 10) | `display_logic.py` |

### Surface table (rule `feature-surfaces.md`)

Done in this lap, or "N/A" with the reason. Device = the panel and pads, web = the display's own page, HA = this integration, API = `/api/v1`.

| Feature | Device (panel / pads) | Web page | HA | API |
|---|---|---|---|---|
| Events ring | the events happen there (timer zero, break, habit, alarm, countdown, 3-pad hold); nothing to press | Status lists the last 8 in words | bus event `smartghar_display_event` | `state.events` |
| Cards | rotation shows them | Apps editor (lap E) | `display_card`; `template=` in a feed line makes one | `PUT /cards/<id>` |
| Slots push | shown by a bound card | Slots in Status (count) | `display_push` (single or batch), feed lines | `POST /push` |
| Counters | Right / Centre tap +, Left -, hold = reset | not editable yet (gap) | `Counter <app>` sensor, `display_counter` | `counter_*` commands, `state.counters` |
| Timers | Centre tap start / pause | Status only | `Timer <app>` sensor, `timer_done` bus event, `display_command` | `timer_*`, `state.timers` |
| Scoreboard | Left / Right tap | no | `Score <app>` sensor, `display_command score_inc` | `score_*`, `state.scores` |
| Pinned app | pin / unpin by command or pads | Apps page | `App pinned` binary sensor, `display_command pin|unpin` | `pin` / `unpin`, `state.pinned` |
| Service faults | status icon "!" | Status in words | four diagnostic binary sensors + the existing Fault | `state.fault[]` |
| Touch behaviour | applies on the pads | Device page select | `Touch behaviour` select | config `touch_model` |
| Generic command | n/a | n/a | `display_command` | `POST /devices/1/command` |

1. Automatic behaviour has a manual override: the feeds only push; the display keeps working from its own slots. A card the feed made can be edited or removed on the page (the feed never recreates a card whose id exists).
2. Stuck states: a display reboot loses slots (HA re-pushes when it comes back) and restarts the events `seq` at 1 (HA treats a lower newest seq as a restart and fires the ring as new).
3. Languages: English plus a Hindi DRAFT (lap F2, `translations/HI_DRAFT.md`) for the new entities, the six display services and the options.
4. First-time user: the new entities are plain words; the two noisy ones are off by default.
5. Real-world path: none tested on a device.
6. Docs: this file, `services.yaml`, CHANGELOG.

### Not done in F1: status after lap F2

- DONE in F2: options flow from `GET /schema`; the eight blueprints and README; Hindi names (draft).
- NOT DONE: per-provider fault detail (`GET /providers`: last_error, calls_today). Only the four aggregate fault codes are
  entities. It needs one extra coordinator poll that is skipped when the device lacks the route, plus dynamic entities per
  provider; not started in F2 (lap budget), nothing half-wired.
- A reboot followed by more events than the old `seq` before HA's next look loses some events (the ring cannot tell).
- `display_command` does not validate argument VALUES (the display answers 400); `display_card` checks template, bind, pages, schedule, rules shape only.
- `work_break` and `habit_done` arrive only as bus events (no entity).
- Counter set by a pushed slot: the firmware does not do it; use `display_counter set`.
- The device has no `display_card` retry for a full card pool (8): the error text of the display is shown.

## Lap F2 (19 Dec 2026): options from the schema, blueprints, Hindi

### New in HA

| What | Where |
|---|---|
| Options, display only: field "Also change the settings of one app" (apps that have settings). It opens a page whose fields are generated from `GET /schema` for that app's type; saved with `PUT /apps/<id>` `{rev, params}` (re-reads `rev`, one retry on 409 `stale_rev`). The field is absent when the device has no `/schema` or `/apps` | `config_flow.py`, `display_schema.py`, `api.get_schema`, `api.put_app` |
| Field kinds: int (range as the number box limits), bool, enum (plus an empty "-" for unset), str (limit in BYTES), color (`#rrggbb` or a role), list (comma text or JSON), map/object (JSON text); an unknown kind is JSON text, parsed only; keys the schema does not list are never sent | `display_schema.py` |
| Eight blueprints and a README | `blueprints/automation/smartghar/display-*.yaml`, `README.md` there |
| Hindi draft; services also in `strings.json` | `translations/hi.json`, `HI_DRAFT.md` |
| `services.yaml` made loadable (an F1 bug) | `services.yaml` |

### Surface table additions (rule `feature-surfaces.md`)

| Feature | Device | Web page | HA | API |
|---|---|---|---|---|
| App settings | pads do not edit them | the display's Apps page (lap E) | options step "App settings" (new) | `PUT /apps/<id>` |
| Blueprints | the panel shows the result | n/a | 8 blueprints, one-click import | `display_message`, `display_push`, `display_card` |
| Hindi | n/a (the display page has its own Hindi draft) | n/a | `hi` draft (names, services, options) | n/a |

Gaps, said plainly: the app-settings step covers only parameters the schema lists; it does not reorder, add or remove
apps (the web page does); the blueprints are not selectable from the display page.

### What the tests prove, and what they do not

Proved by tests with the real Home Assistant test harness and a mocked display (`pytest`, 308 tests):

- the options form is built from a fixture that is the REAL served schema (`tests/fixture_schema_served.json`, written by
  the firmware's own `gen_schema.build()`, 29 types), every default in it passes our validator, out-of-range, wrong type,
  unknown type and unknown kind are handled, a new parameter appears without code change, a stale `rev` is retried once;
- each blueprint passes Home Assistant's own blueprint schema, calls only services and fields that exist in
  `services.yaml`, has no entity id or secret in it, and is run end to end: the bodies the display would receive are
  asserted, with hostile text (Hindi, 200 characters) coming out Latin and inside the firmware limits (95 / 24 / 16 bytes);
- every Hindi key exists in English, placeholders and code spans survive, every display translation key used by the code
  has an English and a Hindi name, and the English service texts equal `services.yaml`.

NOT proved (no real Home Assistant, no display): that the form renders in the real frontend; that
`PUT /apps/<id>` with `params` is accepted by the firmware route (the shapes are from the spec and `pd_api.c`, the
partial-update merge behaviour of `put_app_one` is read, not run); that a blueprint imports in the UI; the start-up
trigger (`homeassistant` start) fires in a real boot (tests use "Run actions", where the trigger is empty); the Hindi
wording; hassfest and HACS validation (not run, CI is spent and they are not in the offline test venv).

Firmware notes found while writing the blueprints (not changed): `recipes/recipes.json` uses the icon `music`, which is
not in the schema's icon list (`note` is); the now-playing slot holds 24 characters, so a long title is cut.
