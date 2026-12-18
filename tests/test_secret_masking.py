from scrapefold.engines.base import EngineError


def test_engine_error_masks_query_param_keys() -> None:
    url = "https://api.twingly.com/search?q=x&apiKey=SECRET-1&api_key=SECRET-2"
    exc = EngineError(engine="twingly", message=f"Client error '400' for url '{url}'")
    assert "SECRET" not in exc.message
    assert "SECRET" not in str(exc)
    assert "q=x&apiKey=***&api_key=***" in exc.message
