def test_settings_load():
    from app.config import get_settings

    s = get_settings()
    assert s.APP_NAME == "Headframe"
    assert s.OPERATOR_EMAIL


def test_settings_fail_fast_on_missing_required(monkeypatch):
    from pydantic import ValidationError

    from app.config import Settings

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("OPERATOR_EMAIL", raising=False)
    try:
        Settings(_env_file=None)
        raise AssertionError("expected ValidationError")
    except ValidationError as e:
        missing = {err["loc"][0] for err in e.errors()}
        assert "DATABASE_URL" in missing
        assert "OPERATOR_EMAIL" in missing
