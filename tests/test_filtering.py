from english_cli.filtering import find_candidates


def test_filters_known_cached_stopwords_and_proper_nouns():
    text = "Alice Alice Alice Alice Alice Alice alice answered the resilient resilient question"
    candidates = find_candidates(
        text,
        dict_words={"question"},
        known_words={"answered"},
    )
    assert candidates == [("resilient", 2)]


def test_limit_is_applied_after_frequency_sorting():
    text = "amber amber amber blue blue cedar"
    assert find_candidates(text, limit=2) == [("amber", 3), ("blue", 2)]
