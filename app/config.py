"""Approved prices, scenarios and time limits, and settings from the environment."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The user, password and database have no defaults, so a missing value
    # stops the app at startup instead of failing later.
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str

    @property
    def database_url(self) -> URL:
        # URL.create handles special characters in the password safely.
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


# Prices in whole nano-dollars ($1 = 1,000,000,000 nano-dollars).
PRICE_PER_CALL = 1_000_000
PRICE_PER_INPUT_TOKEN = 1_000
PRICE_PER_CACHED_INPUT_TOKEN = 100
PRICE_PER_OUTPUT_TOKEN = 4_000
PRICE_PER_REASONING_TOKEN = PRICE_PER_OUTPUT_TOKEN  # reasoning is billed as output

# Simulated usage. The customer picks a name; the server sets the token counts.
SCENARIOS = {
    "small": {
        "input_tokens": 10,
        "cached_input_tokens": 0,
        "output_tokens": 10,
        "reasoning_tokens": 0,
    },
    "standard": {
        "input_tokens": 200,
        "cached_input_tokens": 1_000,
        "output_tokens": 100,
        "reasoning_tokens": 50,
    },
    "large": {
        "input_tokens": 4_000,
        "cached_input_tokens": 3_000,
        "output_tokens": 2_000,
        "reasoning_tokens": 1_000,
    },
}

# PostgreSQL's time limits for recording usage. Waiting for the lock is part of the
# transaction, so LOCK_TIMEOUT must be the shorter one.
LOCK_TIMEOUT = "2s"
TRANSACTION_TIMEOUT = "5s"
# By then, PostgreSQL has ended any transaction that was stuck.
BUSY_RETRY_SECONDS = 5

# How the API notices a silent network failure. An open connection counts as dead after
# about 11 seconds without any answer. The keepalive (5 + 3 * 2 seconds) works only
# while we wait quietly. tcp_user_timeout covers a message that we have just sent, such
# as COMMIT. It works on Linux; macOS ignores it.
CONNECTION_SETTINGS = {
    "connect_timeout": 3,
    "keepalives": 1,  # on
    "keepalives_idle": 5,  # quiet time before the first "are you there?"
    "keepalives_interval": 2,  # time between the questions
    "keepalives_count": 3,  # unanswered questions before giving up
    "tcp_user_timeout": 11_000,  # the only one in milliseconds
}
