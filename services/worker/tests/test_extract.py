from worker.main import extract


async def test_returns_expected_shape():
    result = await extract(b"hello", "x.pdf")
    assert result == {"filename": "x.pdf", "byte_length": 5, "fields": {}}


async def test_handles_empty_payload():
    result = await extract(b"", "empty.pdf")
    assert result["byte_length"] == 0
    assert result["filename"] == "empty.pdf"


async def test_handles_unicode_filename():
    result = await extract(b"data", "résumé.pdf")
    assert result["filename"] == "résumé.pdf"


async def test_byte_length_matches_payload():
    payload = b"\x00" * 1024
    result = await extract(payload, "big.pdf")
    assert result["byte_length"] == 1024
