# hi.json is an unreviewed draft

`hi.json` has no comment header because JSON cannot carry one (and Home Assistant's translation validation rejects
unknown keys). So this note stands in for it.

The Hindi names and strings for the PixelDisplay entities, services and options (laps D to F2) were written without a
native review. Brand names (SmartGhar, PixelDisplay, Home Assistant, Assist), units, entity ids, slot ids, service and
command names, colour codes and placeholders such as `{app}` and `{help}` are deliberately kept in Latin.

Anything missing from `hi.json` falls back to English (`en.json` is identical to `strings.json`).
`tests/test_translations_display.py` checks that every `hi` key exists in `en`, that placeholders and `code` spans
survive, and that every display translation key used in the code has a Hindi name.
