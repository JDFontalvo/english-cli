import json

from english_cli.data import merge_json_objects, merge_known_words


def test_known_words_are_union_and_deduplicated(tmp_path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("Serendipity\nresilient\n", encoding="utf-8")
    second.write_text("RESILIENT\namber\n", encoding="utf-8")
    assert merge_known_words(first, second) == {"serendipity", "resilient", "amber"}


def test_json_caches_are_merged_by_word(tmp_path):
    first = tmp_path / "dict1.json"
    second = tmp_path / "dict2.json"
    first.write_text(json.dumps({"amber": {"definitions": ["golden"]}}), encoding="utf-8")
    second.write_text(json.dumps({"amber": {"examples": ["An amber glow"]}, "cedar": {"definitions": ["wood"]}}), encoding="utf-8")
    assert merge_json_objects(first, second) == {
        "amber": {"definitions": ["golden"], "examples": ["An amber glow"]},
        "cedar": {"definitions": ["wood"]},
    }
