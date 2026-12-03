"""Runtime settings, read from BRIDGE_* environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path("/data/bridge.db")
    auth_mode: str = "static"
    tokens_file: Path = Path("/etc/bridge/tokens.yaml")
    max_wait_seconds: float = 50
    online_window_seconds: float = 300
    log_level: str = "info"
    host: str = "0.0.0.0"
    port: int = 8000

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        d = cls()
        return cls(
            db_path=Path(env("BRIDGE_DB_PATH", str(d.db_path))),
            auth_mode=env("BRIDGE_AUTH_MODE", d.auth_mode),
            tokens_file=Path(env("BRIDGE_TOKENS_FILE", str(d.tokens_file))),
            max_wait_seconds=float(env("BRIDGE_MAX_WAIT_SECONDS", d.max_wait_seconds)),
            online_window_seconds=float(env("BRIDGE_ONLINE_WINDOW_SECONDS", d.online_window_seconds)),
            log_level=env("BRIDGE_LOG_LEVEL", d.log_level),
            host=env("BRIDGE_HOST", d.host),
            port=int(env("BRIDGE_PORT", d.port)),
        )
