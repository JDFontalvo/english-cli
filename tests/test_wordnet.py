from english_cli.wordnet import lookup_meanings


def test_wordnet_returns_multiple_senses_for_polysemous_words():
    meanings = lookup_meanings("bank")

    assert len(meanings) > 1
    assert any("financial institution" in item["definition"] for item in meanings)
    assert all(meaning["definition"] for meaning in meanings)
    assert {meaning["pos"] for meaning in meanings} <= {
        "noun",
        "verb",
        "adjective",
        "adverb",
    }


def test_wordnet_returns_no_senses_for_unknown_words():
    assert lookup_meanings("notawordthatappearsinwordnet") == []


def test_wordnet_resolves_regular_and_irregular_inflections():
    assert any("motor vehicle" in item["definition"] for item in lookup_meanings("cars"))
    assert any("young" in item["definition"] for item in lookup_meanings("children"))
