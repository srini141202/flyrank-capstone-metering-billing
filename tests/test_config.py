from app.config import Settings


def test_password_reaches_the_database_url_but_is_hidden_when_printed():
    settings = Settings(
        _env_file=None,
        postgres_user="demo",
        postgres_password="p@ss/word",
        postgres_db="demo_db",
    )

    assert settings.database_url.password == "p@ss/word"
    assert "p@ss/word" not in repr(settings)
    assert "p@ss/word" not in str(settings.database_url)
