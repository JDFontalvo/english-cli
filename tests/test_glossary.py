from english_cli.glossary import chunk_items


def test_glossary_chunking():
    assert chunk_items(range(65), 30) == [list(range(30)), list(range(30, 60)), [60, 61, 62, 63, 64]]


def test_glossary_chunking_rejects_zero_size():
    try:
        chunk_items(["word"], 0)
    except ValueError:
        pass
    else:
        raise AssertionError("Expected ValueError")
