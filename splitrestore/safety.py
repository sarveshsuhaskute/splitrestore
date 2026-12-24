"""Guards for destructive commands. Every wipe calls these first."""
import ipaddress
import json
import socket
import urllib.request
from urllib.parse import urlsplit

COMPOSE_HOSTS = {"floci", "postgres", "seaweedfs", "rabbitmq", "ledger", "recorder", "private-api",
                 "private-worker-1", "private-worker-2"}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class UnsafeTarget(RuntimeError):
    pass


def assert_local(url):
    """Accept only this machine or a container of this project on a private address."""
    host = urlsplit(url).hostname
    if host in LOOPBACK:
        return url
    if host not in COMPOSE_HOSTS:
        raise UnsafeTarget(f"Refusing to continue: {host!r} is not a local endpoint")
    for info in socket.getaddrinfo(host, None):
        if not ipaddress.ip_address(info[4][0]).is_private:
            raise UnsafeTarget(f"Refusing to continue: {host!r} resolves to a public address")
    return url


def assert_owned(name):
    """Accept only resources that belong to this project."""
    if not (name.startswith("medroute-") or name.startswith("medroute_")):
        raise UnsafeTarget(f"Refusing to touch {name!r}: it does not belong to this project")
    return name


def assert_emulator(endpoint, sts):
    """The AWS endpoint must be the Floci emulator, not merely something on a local port."""
    assert_local(endpoint)
    with urllib.request.urlopen(f"{endpoint}/_floci/health", timeout=5) as r:
        json.load(r)
    account = sts.get_caller_identity()["Account"]
    if account != "000000000000":
        raise UnsafeTarget(f"Refusing to continue: account {account} is not the emulator's dummy account")
