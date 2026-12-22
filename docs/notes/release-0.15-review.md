# Release 0.15 robustness review (22 Dec 2026)

Independent review of `release/0.15` at 3c369a1. Review only: no code changed. Baseline: 369 tests pass.

Method: I compared the voice code with HA core 2026.10 `components/wyoming/assist_satellite.py` (the code it was adapted
from), then grepped for risky constructs and read those sections. Findings marked CONFIRMED were proved with throwaway
tests. These ran from a scratch copy of `tests/`, against this tree's `custom_components`, and none were added to the
repo. hassfest and the HACS action were not run (CI is blocked until 1 Jan 2027). Section 3 is a local stand-in for them.

Verdicts:
- **CONFIRMED**: proved by a test or script.
- **LIKELY**: read from the code, not run.
- **QUESTION**: needs a decision or a fact I could not check.

## 1. Findings

| ID | Sev | Area | file:line | What happens | Proposed fix | Verdict |
|---|---|---|---|---|---|---|
| V1 | major | voice | `assist_satellite.py:433-437`, `438-441` | When the Wyoming link drops mid-utterance, `run()` only puts `None` on the audio queue. That ends the STT stream *normally*, so the pipeline transcribes the partial audio and **runs the intent on a cut-off command**. Core cancels the run here (`_cancel_running_pipeline()`, core lines 464 and 475); this port dropped that call. | In both the `except` and the `finally` of `run()`, after the queue `None`, `await self._cancel_running_pipeline()`, as core does. | LIKELY (core diff) |
| V2 | major | voice | `assist_satellite.py:284-285`, `646-648` | If the link drops after TTS starts, the satellite stays **"responding" indefinitely**. `on_pipeline_event` returns early when `_client is None`, so `_stream_tts` never runs, and its `finally` (which schedules `_tts_timeout`) is never reached. The state only clears on the next utterance. Core behaves the same, but here V1 makes it the normal outcome: every drop mid-utterance runs the pipeline on into TTS and ends here. It is not a narrow timing window. | In `run()`'s error path and teardown, call `self.tts_response_finished()` after cancelling the pipeline. Also call it in `on_pipeline_event` for `TTS_END` when `_client is None`. This goes beyond core. | CONFIRMED: TTS_START, then client dropped, then TTS_END and RUN_END; 3 s later the state is `responding` |
| V3 | major | voice | `assist_satellite.py:166-172` | Availability ignores the Wyoming link. With HTTP up but the voice port refused (voice server crashed, wrong port, the single client slot held by someone else), the satellite shows **"idle"** while it retries every 10 s and hears nothing. When the unit is fully off the network, this entity does go `unavailable` (the poll fails). | Add a `_connected` flag: set after `RunSatellite` is written, cleared in `_disconnect()`, with `async_write_ha_state()` on each change. `available` also requires it, after a short start-up grace period. Expose the same flag (plus the unit's own `voice.ha_connected`) as a diagnostic connectivity binary_sensor "Voice link". | CONFIRMED: port closed, HTTP OK gives `idle` with `_client=None`; HTTP timing out gives `unavailable` |
| V3b | — | voice | (live symptom) | The satellite showed "idle" for a day while the speaker was off the network. V3's test shows this entity goes `unavailable` in that case. So the entity seen was most likely the **stock Wyoming satellite**, which core never marks unavailable. That is an inference, not a proof. It can be settled read-only: check in HA history which platform's `assist_satellite` entity showed "idle". | Check the history before attributing it. | QUESTION |
| V11 | minor | voice | `assist_satellite.py:166-172`, `478-480` | With `voice.enabled` false, the entity reads unavailable, but the run loop stays connected. It still accepts `RunPipeline` and audio, and nothing in HA gates on `enabled` or `muted`: the firmware is the only gate against stray wake-ups. Core stops its loop on mute and sends `PauseSatellite`. This is the documented mute divergence; this row is its consequence. | Stop or pause the loop (`PauseSatellite`) while `enabled` is false or `muted` is true, and resume on change. Alternatively, ignore `RunPipeline` in that state. | LIKELY |
| V4 | major | voice / migration | `voice_migration.py:55-60`, `77-84`; `repairs.py` confirm step | `find_stock_wyoming` matches on the **title alone**. With two Auvras of the same name (for example a factory default "Auvra"), unit A matches unit B's stock entry, even though its `unique_id` names another instance (`auvra-2222`). Three things follow: (a) A's satellite is paused as "in conflict"; (b) `async_follow_stock_wyoming` **rewrites B's stock host to A's IP** and reloads it; (c) if B also has a SmartGhar entry, the two entries **ping-pong the host and reload the stock entry on every coordinator update** (every 30 s and every WS snapshot). The repair flow would also offer to delete B's entry. | When the stock `unique_id` carries an `auvra-xxxx` instance, match only on that instance. Use the name only when there is no instance. Never repoint on a name match alone (repoint on host or instance only). | CONFIRMED: B's host went .50, .51, .50, .51, .50, .51 with 6 reloads over 3 rounds; both entries reported a conflict |
| C1 | major | config flow | `config_flow.py:194-202`; `coordinator.py:102-103`; `config_flow.py:135` | **Regression in 0.15** (cb8f4ab, DotSync lap G1). In 0.13.2 a 401 became `UpdateFailed`: the entity went unavailable and polling retried. Now every 401 raises `ConfigEntryAuthFailed`, but reauth works only for devices that pair (DotSync). A LAN Auvra or TankSync with a manual `local_token` aborts with `reauth_unsupported` and its entry stops. Re-adding it aborts as `already_configured` without taking the new token, so **the only recovery is deleting the entry**, and that loses entity ids and history. | Raise `ConfigEntryAuthFailed` only for devices that pair (keep `UpdateFailed` otherwise), or add a reauth step with a token field for non-pairing devices: probe with the new token, then `async_update_reload_and_abort`. | CONFIRMED: reauth on a token entry aborts `reauth_unsupported`; `git show origin/main` coordinator has no auth mapping |
| V5 | minor | voice | `assist_satellite.py:438-441` | Teardown never sends `PauseSatellite` before disconnecting. Core does, so the satellite stops streaming at once on unload, conflict or reload. | Send `PauseSatellite()` in the `finally` when `_client` is set, with errors suppressed, as core lines 479-489 do. | LIKELY (core diff) |
| V6 | minor | voice | `assist_satellite.py:725-726` | Timer events are dropped while the link is down and never replayed. A timer that finishes during a Wi-Fi blip or unit reboot **never rings**, and the unit loses its timer list on reconnect. Core behaves the same. | After reconnect, re-send `TimerStarted` for every active timer on this device from the intent timer manager, and send `TimerFinished` for any that ended while the link was down. | LIKELY |
| V7 | minor | voice | `assist_satellite.py:708-711` | No STT watchdog. If the unit stops sending audio without `AudioStop` but still answers pings, the pipeline waits on the queue for ever and the state stays "listening". It recovers only on the next wake. Core behaves the same. | Wrap `queue.get()` in a timeout (for example 10 s without a chunk while a pipeline runs) that ends the stream and cancels the run. | LIKELY |
| V8 | minor | voice | `assist_satellite.py:259-266` | `start_satellite` returns early when the old task is not done. If the old task has already left its `while` and is in `finally` (awaiting disconnect), it then exits and **nothing restarts it** until the entry reloads. The window is narrow: a conflict that clears while the task is stopping. | Await or cancel the old task before starting a new one, or, in `finally`, restart when `is_running` became true again. | LIKELY |
| V9 | minor | voice | `assist_satellite.py:383-419` | `async_announce`: if a write fails mid-stream, the ffmpeg subprocess is neither killed nor awaited. `self._client` can also become `None` between writes (`AttributeError`). Core behaves the same. | Capture `client = self._client` once; in `finally`, `proc.kill()` and `await proc.wait()` with errors suppressed. | LIKELY |
| V10 | minor | voice-ready | `voice_ready.py:53`, `127-155`, `195-215` | The ledger (`smartghar.voice_ready`) is read, modified and written by separate `Store` instances with no lock. Two entries setting up together (two Auvras, or an Auvra plus a TankSync after a restart) can overwrite each other. A lost record means exposure is not reverted, or `wyoming_advertise` is not restored when the entry is removed. | One module-level `Store` plus an `asyncio.Lock` around each load-modify-save. | LIKELY |
| C2 | minor | diagnostics | `diagnostics.py:44` | Downloading diagnostics for a USB (serial) entry crashes: `SmartGharSerialCoordinator` has no `info`, `devices` or `led`. | Branch on the coordinator type; return the serial link state instead. | CONFIRMED: `AttributeError: ... no attribute 'info'` |
| C3 | minor | diagnostics | `diagnostics.py:18`, `37`, `42` | Redaction misses: `mac` (every tank and TX device carries one), `coordinator.name` (contains the MAC-derived hub_id), and `last_exception` (contains `http://<ip>/api/v1/info`). | Add `mac` to `REDACT_KEYS`; drop or redact the name; scrub the host from the exception text. | CONFIRMED (read; the exception text with the IP shows in the coordinator log line) |
| C4 | minor | setup | `__init__.py:238-242`; `coordinator.py:388-403` | `start_ws()` starts a hass-level WS task plus the 2 s switch poll and 60 s history poll. Neither is tied to the entry. If anything after it raises (`async_sync_voice`), setup fails, unload never runs, and they **keep polling forever**. | Register `coordinator.stop_ws` with `entry.async_on_unload` right after `start_ws()`, or start the WS task with `entry.async_create_background_task`. | LIKELY |
| C5 | minor | api | `api.py:177` (and the PUT/POST twins) | A truncated or non-JSON 200 body (for example mid-reboot) raises `json.JSONDecodeError`, which is not caught. The coordinator logs "Unexpected error" with a traceback, and the config flow shows an unhandled error, instead of "cannot connect". | Catch `ValueError` with the transport errors and raise `SmartGharCannotConnect` (or `SmartGharApiError`). | LIKELY |
| C6 | minor | setup | `__init__.py:216-229`; `coordinator.py:511-512` | WS snapshots overwrite `capabilities`. If a firmware's snapshot list ever differs from its `/api/v1/info` list, every snapshot schedules a reload, and each reload re-reads `/info`: a reload loop. | Compare only polled `/info` capabilities, or debounce: two consecutive differing reads before reloading. | QUESTION (depends on firmware) |
| M1 | minor | manifest | `hacs.json:4`; `manifest.json` requirements | The declared minimum is HA 2026.3, but voice is tested on 2026.10 only, and `wyoming==1.10.2` is an exact pin equal to core 2026.10's pin. On an older HA whose core `wyoming` pins another version, the two requirements reinstall each other. `package_constraints.txt` has no wyoming line, and 2026.3's pin could not be checked offline. | Raise `homeassistant` to the oldest version actually tested (2026.10.0), or run the suite on 2026.3 before keeping it. | QUESTION |
| P1 | minor | PlaySync | `bar_logic.py:165-167`, `222-224` | The light cannot leave an effect. HA's `effect: "off"` is refused ("unknown effect 'off'"), and `effect` reads `None` instead of `"off"`. The contract allows writing `effect: null`. | Add `EFFECT_OFF` to `effect_list`, map it to `{"effect": null}`, and report `"off"` when the device's effect is null. | CONFIRMED (`light_fields(effect="off")` raises) |
| P2 | minor | PlaySync | `bar_services.py:72` | `_target` sends to the entry's *first* bar, not the targeted entity's device. This is correct for the standalone contract (one bar, id 1), but wrong if a hub ever lists several bars. | Resolve the device id from the entity's unique_id (`..._bar_<id>_...`). | LIKELY |
| P3 | minor | DotSync | `display_feed.py:97`, `130`, `139`, `148-151`, `172-197` | While the display is offline, every feed still pushes, one after another, each waiting the full 10 s timeout. Push tasks use `hass.async_create_task`, so they can outlive an unload. | Skip pushes while `not coordinator.last_update_success` (the comeback re-push already exists). Use `entry.async_create_background_task`. | LIKELY |

Count: **0 critical, 5 major (V1, V2, V3, V4, C1), 16 minor, plus 1 open question on the live symptom (V3b).**

Also checked, no finding:
- **Blocking I/O in the event loop:** none found. The only sync file-style call is `wave.open` on an in-memory `BytesIO`
  (`assist_satellite.py:754`). Serial opens use pyserial-asyncio.
- **Reconnect backoff:** a fixed 10 s retry and a 3 s restart after an error, the same as core. An OS-level TCP connect
  timeout can stretch one attempt to about 1-2 minutes when the unit is off the network.
- **Unload:** entry background tasks (the satellite run, pipelines, timeouts) are cancelled by HA on unload
  (`config_entries.py` `_async_process_on_unload`). The WS task is stopped in `async_unload_entry`. C4 covers the failed
  setup case.

PlaySync wire format: everything in `docs/protocol/v1.md` lines 295-338 is unverified on hardware. The parts a real firmware
is most likely to contradict:
- `brightness` 1-100 rather than 0-255;
- `color` as an array rather than a hex string;
- `effect: null` to clear an effect;
- `players` as a bare integer;
- the event ring shape (`seq` and a reboot detected by a lower `seq`);
- the command answers `{"ok", "msg"}`;
- `info.model` or `variant` naming;
- the `alert` defaults (`pattern: "pulse"`).

Gating is correct for all of them: each entity is created only when its capability is listed, and reads unavailable when
the device is missing.

Streaming, which the owner asked about: the integration already streams in both directions.
- Microphone chunks go into the STT queue as they arrive (`assist_satellite.py:563-565`).
- TTS audio starts on `INTENT_PROGRESS tts_start_streaming`, before `TTS_END` (`323-334`), as in core.

If replies feel "all at once", the cause is outside this code:
- firmware buffering before it sends;
- a non-streaming STT engine (Whisper-style);
- a conversation agent or TTS that does not stream.

## 2. Entity presentation (all additive, no entity_id or unique_id change)

1. Hub `uptime`, `wifi_rssi` and `firmware_version` (`sensor.py:94-115`): add `entity_category=DIAGNOSTIC`. They are hidden
   by default, but once enabled they land among the main sensors. Do the same for tank `voltage` and `tank_rssi`
   (`sensor.py:127-146`).
2. Uptime as a `TOTAL_INCREASING` duration writes a new state on every WS snapshot. A "Last restart" timestamp sensor
   (`device_class=TIMESTAMP`) changes only on reboot and reads better. Add it beside the old one, enabled by default and
   diagnostic.
3. A **"Voice link"** binary_sensor (`device_class=CONNECTIVITY`, diagnostic) on the Auvra: the satellite's TCP link plus
   `voice.ha_connected`. It makes V3 visible without opening logs.
4. Add an `icons.json` keyed by `translation_key`, replacing the `_attr_icon` constants (about 75 across 13 files). It also
   gives state-based icons, for example mic muted versus live, and the bar mode.
5. Device info (`device_info.py:41-60`): add `connections={(CONNECTION_NETWORK_MAC, mac)}` where the hub_id or info carries
   the MAC, and `serial_number`. Keep `configuration_url` (already there).
6. Light effect: expose `"off"` (P1), so the more-info dialog can return the bar to plain colour.
7. Hindi (`translations/hi.json`, new in 0.15): 90 keys are missing. The largest groups: entity.sensor 17, config.step 15,
   entity.select 14, entity.number 11, config.error 10. HA falls back to English, but the feature-surface rule asks for
   Hindi on Auvra strings: at least the config errors and the voice entities.
8. Services: `refill_marker`, `reset_consumption` and `test_buzzer` have names only inline in `services.yaml`, while the
   display and bar services are also in `strings.json`. That is harmless for a custom integration, but add them to
   `strings.json` (and `hi.json`) for consistency.

## 3. hassfest / HACS stand-in checks (local)

- `strings.json` and `translations/en.json` have identical key trees. `hi.json` has no extra keys.
- Every literal `translation_key` in the code has an `entity.*` string, except `assist_satellite`. That one is harmless:
  `_attr_name = None`.
- Every service in `services.yaml` exists in code. Fields match `strings.json` for every translated service.
- Issues `stock_wyoming` (with `fix_flow`), `bad_host` and `confirm_refused`, and aborts `reauth_successful` and
  `reauth_unsupported`, all have strings.
- Every `selector` in `services.yaml` passes `homeassistant.helpers.selector.validate_selector` (the validator hassfest
  uses).
- Every `entity.*.*.state`, `state_attributes` and `selector.*.options` key matches `^[a-z0-9-_]+$`. `en.json` has no
  `[%key:` references.
- Component imports added since main:
  - in `dependencies`: `assist_pipeline`, `assist_satellite`;
  - entity platforms: allowed;
  - on hassfest's allow-list: `homeassistant`, `repairs`, `persistent_notification`, `diagnostics`;
  - in `after_dependencies`: `media_source`;
  - `tts`: imported without being listed, exactly as core `wyoming` does (it comes in through `assist_pipeline`).
- `manifest.json` keys are sorted after `domain` and `name`, `version` is present, `iot_class` is valid, and the brand
  icons are in `brand/`.
- These checks found nothing that should fail hassfest or HACS. M1 is the only open question. Note that the whole voice
  code is new relative to `main`, so hassfest has never run on it in CI.

## 4a. Fixed in 0.15 (22 Dec 2026)

Each fix began with a test that failed on the unfixed code. Suite after the last fix: 389 passed, ruff clean.

| Finding | Commit | Test(s) | Notes |
|---|---|---|---|
| V1 | 4f19b82 | `tests/test_voice_link.py::test_dropped_link_mid_utterance_runs_no_command`, `::test_stop_cancels_a_running_utterance` | `run()` cancels before any await, and also cancels the accept task (a run not yet started). `stop_satellite()` cancels synchronously too (unload, conflict). Not changed: `_pipeline_changed` (select change) still only queues None, same as core. |
| V2 | 4f19b82 | `::test_dropped_link_while_responding_returns_to_idle`, `::test_disconnect_in_run_clears_responding` | Idle on the error path and on teardown, and on `TTS_END` with no client. Beyond core. |
| V5 | 4f19b82 | `::test_unload_sends_pause_before_closing` (real socket) | `PauseSatellite` before disconnect in `run()`'s `finally`, as core does. |
| C1 | f963ca4, bccd596 | `tests/test_auth_retry.py` (6 tests); `test_display_pairing.py::test_a_401_on_the_poll_starts_reauthentication` kept, now with the display's info | One rule, `api.needs_pairing` on the same tokenless probe, for the coordinator and the reauth step (no cached info, so the two can never disagree). Non-pairing: `UpdateFailed`. Also: adding the unit again with a new token updates the entry (the recovery path). |
| V4 | 39a5670, b99b9d9 | `tests/test_voice.py::test_two_same_named_auvras_never_claim_each_others_stock_entry`, `::test_stock_entry_without_instance_matches_on_host_only`, `::test_another_units_stock_entry_at_our_address_is_not_claimed` | An entry with an instance (exact `auvra-xxxx` before the first dot) matches only that unit, even at this unit's address; an entry without one matches on host; the name never. Only an instance match is repointed. Residual: a stale foreign entry at this unit's IP can still hold the unit's single Wyoming slot; no repair is raised for it, but the Voice link sensor shows the link down. The existing single-unit follow test passes unchanged. |
| V3 | 0297a9f | `tests/test_voice_link.py::test_satellite_unavailable_when_the_voice_link_stays_down`, `::test_brief_reconnect_does_not_flap`, `::test_voice_link_sensor_*`, `::test_voice_link_is_named_in_english_and_hindi` | 30 s grace from start-up or a drop, re-checked after every failed reconnect (10 s) and every coordinator update; no new timer. Voice off still reads unavailable (unchanged). Voice link sensor `smartghar_<hub>_voice_link`: the satellite's link while it runs, else the unit's `voice.ha_connected`. |

## 4. Recommended fixes for this release (in order)

1. **V1 + V2 + V5**, one change in `run()`: cancel the running pipeline and send `PauseSatellite` on every error and on
   teardown (V1 and V5 are core parity), and mark the response finished (V2, beyond core). It is small.
2. **C1** (a 0.15 regression): keep 401 as `UpdateFailed` for non-pairing devices, or give them a token reauth step.
3. **V4**: match a stock Wyoming entry by mDNS instance when it has one, and never repoint on a name match. Add a
   two-unit test.
4. **V3 + presentation item 3**: tie satellite availability to the Wyoming link, and add the "Voice link" diagnostic
   sensor.
5. **C4**: bind `stop_ws` to `entry.async_on_unload` as soon as `start_ws()` runs.
6. **C2 + C3**: diagnostics, covering the USB branch and the redaction of `mac`, name and exception text.
7. **P1**: effect "off" on the PlaySync light, before the firmware freezes the contract.
8. **M1**: raise `hacs.json` `homeassistant` to 2026.10.0, unless 2026.3 gets a test run.
