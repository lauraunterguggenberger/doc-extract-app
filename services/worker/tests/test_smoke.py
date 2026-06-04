import asyncio

from worker.main import extract


def test_extract_stub() -> None:
    result = asyncio.run(extract(b"hello", "x.pdf"))
    assert result["byte_length"] == 5
    assert result["filename"] == "x.pdf"
