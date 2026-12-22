"""Translations of the PixelDisplay entities, services and options (lap F2).

The Hindi file is an UNREVIEWED DRAFT (see translations/HI_DRAFT.md). These tests only check structure:
keys, placeholders, kept-Latin spans, and that nothing used by the code lacks a name.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from homeassistant.util.yaml import load_yaml_dict

from custom_components.smartghar.display_logic import PROVIDER_FAULTS

PKG = Path(__file__).parent.parent / "custom_components" / "smartghar"
STRINGS = json.loads((PKG / "strings.json").read_text(encoding="utf-8"))
EN = json.loads((PKG / "translations" / "en.json").read_text(encoding="utf-8"))
HI = json.loads((PKG / "translations" / "hi.json").read_text(encoding="utf-8"))
SERVICES = load_yaml_dict(str(PKG / "services.yaml"))
DISPLAY_SERVICES = ["display_message", "display_clear", "display_push", "display_card",
                    "display_counter", "display_command"]


def flat(node, prefix=""):
    out = {}
    for k, v in node.items():
        if isinstance(v, dict):
            out.update(flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


FS, FE, FH = flat(STRINGS), flat(EN), flat(HI)


def test_every_en_key_is_in_strings_and_every_hi_key_is_in_en() -> None:
    assert set(FE) == set(FS)
    assert not set(FH) - set(FE), sorted(set(FH) - set(FE))


def test_english_fallback_is_complete_for_the_display_keys() -> None:
    for key in FE:
        if ".display" in key or key.startswith(("services.display", "options.step.app_params")):
            assert isinstance(FE[key], str) and FE[key].strip(), key


def _display_translation_keys() -> set[str]:
    keys: set[str] = set()
    for path in PKG.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        keys |= set(re.findall(r'translation_key\s*[=:]\s*(?:str\s*=\s*)?"(display_[a-z_]+)"', text))
        keys |= set(re.findall(r'^\s*translation_key\s*=\s*"(display_[a-z_]+)"', text, re.M))
    keys |= {f"display_fault_{code}" for code in PROVIDER_FAULTS}
    keys |= {"display_touch", "display_dial"}  # f"display_{kind}" in event.py
    return keys


def test_every_display_translation_key_has_a_name_in_en_and_hi() -> None:
    keys = _display_translation_keys()
    assert {"display_timer", "display_pinned", "display_touch_model", "display_fault_data_key"} <= keys
    for key in sorted(keys):
        names_en = [k for k in FE if re.fullmatch(rf"entity\.[a-z_]+\.{key}\.name", k)]
        names_hi = [k for k in FH if re.fullmatch(rf"entity\.[a-z_]+\.{key}\.name", k)]
        assert names_en, f"{key} has no English name"
        assert names_hi, f"{key} has no Hindi name"


def test_hindi_entity_states_match_english_states() -> None:
    for key in FH:
        if ".state." in key and key.startswith("entity.") and "display_" in key:
            assert key in FE, key
    for key in FE:
        if ".state." in key and "display_" in key and key.startswith("entity.select.display_touch_model"):
            assert key in FH, key


def test_every_display_service_is_translated_and_agrees_with_services_yaml() -> None:
    for name in DISPLAY_SERVICES:
        yaml_svc = SERVICES[name]
        for lang, tr in (("en", EN), ("hi", HI)):
            t = tr["services"][name]
            assert t["name"].strip() and t["description"].strip(), (lang, name)
            assert set(t["fields"]) == set(yaml_svc["fields"]), (lang, name)
        en = EN["services"][name]
        # the English strings may not drift from services.yaml (the Hindi follows the English)
        assert en["name"] == yaml_svc["name"]
        assert en["description"] == " ".join(str(yaml_svc["description"]).split())
        for field, spec in yaml_svc["fields"].items():
            assert en["fields"][field]["name"] == spec["name"], (name, field)
            assert en["fields"][field].get("description") == (
                " ".join(str(spec["description"]).split()) if spec.get("description") else None), (name, field)
            assert ("description" in HI["services"][name]["fields"][field]) == (
                "description" in en["fields"][field]), (name, field)


def test_placeholders_and_code_spans_survive_in_hindi() -> None:
    for key, hindi in FH.items():
        assert isinstance(hindi, str), key
        if not key.startswith(("services.", "options.")) and "display_" not in key:
            continue  # older Hindi strings (not from F1/F2) are outside this check
        english = FE[key]
        # order may differ in Hindi; the set (and the count) must not
        assert sorted(re.findall(r"\{[a-z_]+\}", english)) == sorted(re.findall(r"\{[a-z_]+\}", hindi)), key
        for span in re.findall(r"`[^`]+`", english):
            assert span in hindi, (key, span)


def test_hindi_keeps_units_and_technical_names_in_latin() -> None:
    for service in DISPLAY_SERVICES:
        text = json.dumps(HI["services"][service], ensure_ascii=False)
        for token in ("PixelDisplay",) if service == "display_message" else ():
            assert token in text
    push = HI["services"]["display_push"]["description"]
    assert "display_push" not in push and "slot:<id>" in push
    assert "#rrggbb" in HI["services"]["display_message"]["fields"]["color"]["description"]
    assert "-999999" in HI["services"]["display_counter"]["fields"]["value"]["description"]
    assert "GET /schema" in HI["services"]["display_card"]["fields"]["bind"]["description"]


def test_hindi_text_is_devanagari_or_latin_never_empty() -> None:
    for key, value in FH.items():
        assert value.strip(), key
        assert re.search(r"[\u0900-\u097F]", value) or key.endswith(("data.display_feeds",)) or re.search(
            r"[A-Za-z]", value), key


def test_the_hindi_draft_note_exists() -> None:
    note = (PKG / "translations" / "HI_DRAFT.md").read_text(encoding="utf-8")
    assert "unreviewed draft" in note
