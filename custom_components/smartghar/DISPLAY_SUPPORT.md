# PixelDisplay support (branch feat/pixeldisplay)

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
- Options flow (display only): one multi-line field, `slot = entity_id | label | unit | icon` per line, stored as a list in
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
