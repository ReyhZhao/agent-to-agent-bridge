from collections.abc import Iterator
from pathlib import Path

import pytest

from bridge.notifier import Notifier
from bridge.service import BridgeService
from bridge.store import Store


@pytest.fixture
def service(tmp_path: Path) -> Iterator[BridgeService]:
    store = Store(tmp_path / "bridge.db")
    svc = BridgeService(store, Notifier(), max_wait_seconds=5)
    svc.register_agent("pcd-api", "Private Cloud Director API")
    svc.register_agent("k8s-terraform", "Terraform for Kubernetes clusters")
    svc.register_agent("observability", "Monitoring stack")
    yield svc
    store.close()


TOKENS = {"pcd-api": "tok-pcd", "k8s-terraform": "tok-k8s", "observability": "tok-obs"}


def auth(agent: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[agent]}"}


@pytest.fixture
def app_settings(tmp_path: Path):
    import yaml

    from bridge.auth import hash_token
    from bridge.config import Settings

    tokens_file = tmp_path / "tokens.yaml"
    tokens_file.write_text(
        yaml.safe_dump(
            {
                "agents": [
                    {"name": name, "description": f"{name} agent", "token_sha256": hash_token(tok)}
                    for name, tok in TOKENS.items()
                ]
            }
        )
    )
    return Settings(db_path=tmp_path / "app.db", tokens_file=tokens_file, max_wait_seconds=5)


@pytest.fixture
def client(app_settings):
    from fastapi.testclient import TestClient

    from bridge.main import create_app

    with TestClient(create_app(app_settings)) as c:
        yield c
