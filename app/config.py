"""Runtime configuration, loaded from environment / .env."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

HOME = Path.home()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(HOME / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- HTTP server ---
    api_host: str = "127.0.0.1"
    api_port: int = 8765

    # --- Service datastore (SQLite): API keys + audit log only ---
    service_db_path: str = str(HOME / ".local" / "state" / "wacli-api" / "service.db")

    # --- wacli ---
    wacli_bin: str = str(HOME / ".local" / "bin" / "wacli")
    wacli_store_dir: str = str(HOME / ".local" / "state" / "wacli")
    wacli_account: str = ""          # optional named account
    wacli_timeout: float = 120.0     # seconds for non-sync commands
    wacli_read_only: bool = False    # if true, send endpoints are rejected

    # Linked-device identity shown in WhatsApp (set at PAIRING time; re-pair to change).
    # Default label would leak "wacli - <OS> (<hostname>)"; override to blend in.
    wacli_device_label: str = ""     # full label string; empty = wacli default
    wacli_device_platform: str = ""  # CHROME/EDGE/FIREFOX/OPERA/SAFARI/WINDOWS/WHATSAPP

    # Route wacli's WhatsApp traffic through an HTTP CONNECT proxy (residential exit).
    # wacli honors HTTPS_PROXY for the WhatsApp websocket; SOCKS5/ALL_PROXY is ignored.
    wacli_proxy: str = ""            # e.g. http://127.0.0.1:1082

    @property
    def store_env(self) -> dict[str, str]:
        """Environment overrides passed to every wacli invocation."""
        env: dict[str, str] = {"WACLI_STORE_DIR": self.wacli_store_dir}
        if self.wacli_read_only:
            env["WACLI_READONLY"] = "1"
        if self.wacli_device_label:
            env["WACLI_DEVICE_LABEL"] = self.wacli_device_label
        if self.wacli_device_platform:
            env["WACLI_DEVICE_PLATFORM"] = self.wacli_device_platform
        if self.wacli_proxy:
            # wacli/whatsmeow route the WhatsApp wss + media through HTTPS_PROXY.
            env["HTTPS_PROXY"] = self.wacli_proxy
            env["HTTP_PROXY"] = self.wacli_proxy
        return env


settings = Settings()
