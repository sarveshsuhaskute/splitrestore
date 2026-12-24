import pytest

from splitrestore.deployments.private import PrivateDeployment
from splitrestore.deployments.public import PublicDeployment
from splitrestore.safety import UnsafeTarget, assert_local, assert_own_postgres, assert_owned


@pytest.mark.parametrize("url", ["https://dynamodb.us-east-1.amazonaws.com", "http://10.0.0.5:4566", "http://example.com",
                                 "http://localhost.evil.example:4566", "postgresql://u:p@db.example.com/x", ""])
def test_remote_endpoints_are_refused(url):
    with pytest.raises(UnsafeTarget):
        assert_local(url)


@pytest.mark.parametrize("url", ["http://localhost:4566", "http://127.0.0.1:1", "postgresql://u:p@localhost:5432/x"])
def test_local_endpoints_are_accepted(url):
    assert assert_local(url) == url


def test_foreign_resources_are_refused():
    for name in ("orders", "postgres", "customer-bucket", "my-medroute-files", ""):
        with pytest.raises(UnsafeTarget):
            assert_owned(name)
    assert assert_owned("medroute-files")


def test_wipe_refuses_a_real_aws_endpoint(monkeypatch):
    monkeypatch.setenv("SR_AWS_ENDPOINT", "https://dynamodb.us-east-1.amazonaws.com")
    d = PublicDeployment()
    monkeypatch.setattr(d, "_drop_table", lambda t: pytest.fail("a table was deleted"))
    monkeypatch.setattr(d, "empty_files", lambda: pytest.fail("files were deleted"))
    for f in (d.wipe, d.reset):
        with pytest.raises(UnsafeTarget):
            f()


@pytest.mark.parametrize("name,value", [("SR_PG_DSN", "postgresql://u:p@db.example.com:5432"),
                                        ("SR_S3_URL", "https://s3.amazonaws.com"),
                                        ("SR_RABBIT_URL", "amqp://u:p@mq.example.com/")])
def test_private_wipe_refuses_remote_stores(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    d = PrivateDeployment()
    monkeypatch.setattr(d, "_drop_db", lambda s: pytest.fail("a database was deleted"))
    for f in (d.wipe, d.reset):
        with pytest.raises(UnsafeTarget):
            f()


class FakeServer:
    def __init__(self, name):
        self.name = name

    def execute(self, sql):
        return self

    def fetchone(self):
        return (self.name,)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def test_a_foreign_local_postgres_is_refused(monkeypatch):
    """Happened during development: another project took the same port on this computer."""
    assert_own_postgres(FakeServer("splitrestore"))
    for name in ("", "customer-db"):
        with pytest.raises(UnsafeTarget):
            assert_own_postgres(FakeServer(name))
    d = PrivateDeployment()
    monkeypatch.setattr(d, "admin", lambda: FakeServer(""))
    monkeypatch.setattr(d, "_drop_db", lambda s: pytest.fail("a database was deleted"))
    with pytest.raises(UnsafeTarget):
        d.wipe()
