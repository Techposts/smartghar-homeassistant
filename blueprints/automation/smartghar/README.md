# SmartGhar PixelDisplay blueprints

Eight automations for the PixelDisplay (64x32 LED panel), made with the integration's own services
(`display_message`, `display_push`, `display_card`; the other two, `display_counter` and `display_command`, are for your
own automations). Import one, pick your display, pick the entity. Nothing else is needed.

**Status (19 Dec 2026):** each file passes Home Assistant's own blueprint schema and is run end to end in the test suite
against the real integration services with a mocked display (`tests/test_display_blueprints.py`). None has run on a real
Home Assistant or a real display yet.

| File | What it does | Shows on the panel |
|---|---|---|
| `display-doorbell.yaml` | Doorbell (binary sensor or event) rings | Urgent message, bell icon, wakes the panel |
| `display-washer-done.yaml` | Power above a start level, then below an idle level for N minutes | "Washer is done", washer icon |
| `display-tank-low.yaml` | Level sensor falls below a percentage | "Tank low: 18%", urgent by default |
| `display-door-open.yaml` | Door or window sensor open for N minutes | "Front Door open 5 min" |
| `display-energy-live.yaml` | A power sensor, kept live | W, or kW above 1000 W, on a card |
| `display-calendar-next.yaml` | Next event of a calendar | Time (or day and time) and title on a card |
| `display-now-playing.yaml` | A media player | "Title - Artist" on a scrolling card, STOPPED when idle |
| `display-show-entity.yaml` | Any entity | Its state and unit (a % also becomes a level bar) |

## Use

1. Settings, Automations, Blueprints, Import blueprint, paste the file's URL (or copy the files to
   `config/blueprints/automation/smartghar/`).
2. Create an automation from it. **Display** is any entity of your PixelDisplay; its Message box is the easiest to find.
3. The four push blueprints (live power, calendar, now playing, show any entity) also make the card that shows the
   value, once, when Home Assistant starts or when you press "Run actions" on the automation. A card is not made again
   afterwards, so you can edit it on the display page. Switch "Create the card" off if you made the card yourself and
   bind its `main` field to `slot:<slot id>`.

## Limits the blueprints respect (the firmware's own)

- Text on the panel is plain Latin letters, digits and punctuation. Anything else (Hindi, emoji, accents) is dropped
  before it is sent; an entity name that is all Hindi falls back to a plain word ("Door", "Tank").
- A message is at most 95 characters, a slot value 24, a label 16, a unit 6. Longer text is cut, not refused.
- Slot values live 15 minutes (60 s for "stopped") and are refreshed every 5 minutes, so a steady value never shows
  the stale dot. A display that reboots loses its slots; the next 5 minute refresh puts them back.
- Icons used: bell, washer, tank, door, bolt, calendar, note (all in the display's icon list).

## Things to know

- The panel must be on and reachable. Pushes and cards use `continue_on_error`, so a display that is off shows up as a
  failed step in the automation trace, nothing worse.
- Washer: the machine counts as running after 1 minute above the start level, and the wait for "done" gives up after
  6 hours.
- Tank low and door open send one message per crossing, not repeats.
- "Show any entity" shows a number rounded to one decimal; a word state is shown as it is (cut at 24 characters).
