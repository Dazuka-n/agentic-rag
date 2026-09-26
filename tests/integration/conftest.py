"""Testcontainers fixtures. Every test here is skipped when Docker is not reachable."""

import time

import httpx
import pytest

testcontainers = pytest.importorskip("testcontainers")

from testcontainers.core.container import DockerContainer  # noqa: E402
from testcontainers.postgres import PostgresContainer  # noqa: E402
from testcontainers.redis import RedisContainer  # noqa: E402

QDRANT_IMAGE = "qdrant/qdrant:v1.12.4"
POSTGRES_IMAGE = "postgres:16-alpine"
REDIS_IMAGE = "redis:7-alpine"
WAIT_S = 60


def _docker_available() -> bool:
    try:
        from testcontainers.core.docker_client import DockerClient

        return bool(DockerClient().client.ping())
    except Exception:  # any failure to talk to the daemon means "no docker"
        return False


@pytest.fixture(scope="session")
def docker():
    if not _docker_available():
        pytest.skip("docker daemon not available")


def _wait_for_http(url: str, timeout_s: int = WAIT_S) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=2.0).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    msg = f"{url} not ready after {timeout_s}s"
    raise TimeoutError(msg)


@pytest.fixture(scope="session")
def qdrant_url(docker) -> str:
    with DockerContainer(QDRANT_IMAGE).with_exposed_ports(6333) as c:
        url = f"http://{c.get_container_host_ip()}:{c.get_exposed_port(6333)}"
        _wait_for_http(f"{url}/readyz")
        yield url


@pytest.fixture(scope="session")
def postgres_url(docker) -> str:
    with PostgresContainer(POSTGRES_IMAGE, driver="asyncpg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def redis_url(docker) -> str:
    with RedisContainer(REDIS_IMAGE) as r:
        yield f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"
