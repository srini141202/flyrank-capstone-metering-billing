"""Checks that the API can notice a silent network failure."""

import os
import socket
import time

import pytest
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.data.database import make_engine

# macOS has its own name for the quiet time before the first keepalive question.
TCP_KEEPIDLE = getattr(socket, "TCP_KEEPIDLE", None) or socket.TCP_KEEPALIVE


def test_connecting_gives_up_when_the_server_never_answers():
    with socket.create_server(("127.0.0.1", 0)) as silent_server:
        port = silent_server.getsockname()[1]
        engine = make_engine(Settings(postgres_port=port))

        started = time.monotonic()
        with pytest.raises(OperationalError, match="timeout"):
            engine.connect()

    assert 2.5 < time.monotonic() - started < 4.5


def test_keepalive_is_switched_on_for_every_connection(engine):
    with engine.connect() as connection:
        # A copy of the real network socket, so that closing it is harmless.
        copy = os.dup(connection.connection.driver_connection.fileno())
        with socket.socket(fileno=copy) as network:

            def tcp_option(name):
                return network.getsockopt(socket.IPPROTO_TCP, name)

            assert network.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
            assert tcp_option(TCP_KEEPIDLE) == 5
            assert tcp_option(socket.TCP_KEEPINTVL) == 2
            assert tcp_option(socket.TCP_KEEPCNT) == 3


def test_unconfirmed_messages_have_a_time_limit(engine):
    with engine.connect() as connection:
        driver_connection = connection.connection.driver_connection
        settings = driver_connection.info.get_parameters()
        assert settings["tcp_user_timeout"] == "11000"

        # macOS does not have this limit, so only Linux can show that it is applied.
        if hasattr(socket, "TCP_USER_TIMEOUT"):
            copy = os.dup(driver_connection.fileno())
            with socket.socket(fileno=copy) as network:
                option = network.getsockopt(
                    socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT
                )
            assert option == 11_000
