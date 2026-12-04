"""
Configuration and Credentials Manager for INSTAJECTION.
Handles encrypted credential storage and application settings persistence.
"""

import os
import sys
import json
from pathlib import Path
from cryptography.fernet import Fernet


class ConfigManager:
    """Manages encrypted credentials and application settings."""

    CONFIG_DIR_NAME = "Instajection"
    CONFIG_FILE = "config.json"
    KEY_FILE = "secret.key"

    def __init__(self):
        self.config_dir = self._get_config_dir()
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.config_dir / self.CONFIG_FILE
        self.key_path = self.config_dir / self.KEY_FILE
        self._cipher = self._get_cipher()

    # ── Directory ──────────────────────────────────────────────

    def _get_config_dir(self) -> Path:
        """Return portable data dir beside EXE if present, else %APPDATA%/Instajection."""
        is_packaged_exe = getattr(sys, "frozen", False) or (
            Path(sys.executable).name.lower().startswith("instajection")
        )
        if is_packaged_exe:
            exe_dir = Path(sys.executable).resolve().parent
            portable_dir = exe_dir / "Instajection_Data"
            if portable_dir.is_dir() or (exe_dir / "portable.txt").is_file():
                return portable_dir
            if (exe_dir / self.CONFIG_FILE).is_file():
                return exe_dir
        appdata = os.environ.get("APPDATA", os.path.expanduser("~"))
        return Path(appdata) / self.CONFIG_DIR_NAME

    # ── Encryption ─────────────────────────────────────────────

    def _get_cipher(self) -> Fernet:
        """Load or create a Fernet encryption key."""
        if self.key_path.exists():
            key = self.key_path.read_bytes()
        else:
            key = Fernet.generate_key()
            self.key_path.write_bytes(key)
        return Fernet(key)

    def _encrypt(self, text: str) -> str:
        return self._cipher.encrypt(text.encode()).decode()

    def _decrypt(self, token: str) -> str:
        return self._cipher.decrypt(token.encode()).decode()

    # ── Config I/O ─────────────────────────────────────────────

    def _load_config(self) -> dict:
        if self.config_path.exists():
            try:
                return json.loads(self.config_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, Exception):
                return {}
        return {}

    def _save_config(self, config: dict):
        self.config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")

    # ── Credentials ────────────────────────────────────────────

    def save_credentials(self, username: str, password: str):
        """Encrypt and persist login credentials."""
        config = self._load_config()
        config["username"] = self._encrypt(username)
        config["password"] = self._encrypt(password)
        config["remember_me"] = True
        self._save_config(config)

    def load_credentials(self) -> tuple:
        """Return (username, password) or (None, None) if unavailable."""
        config = self._load_config()
        if config.get("remember_me") and config.get("username") and config.get("password"):
            try:
                return self._decrypt(config["username"]), self._decrypt(config["password"])
            except Exception:
                return None, None
        return None, None

    def clear_credentials(self):
        """Remove saved credentials."""
        config = self._load_config()
        config.pop("username", None)
        config.pop("password", None)
        config["remember_me"] = False
        self._save_config(config)

    # ── Settings ───────────────────────────────────────────────

    VALID_ORDERS = ("images_first", "reels_first", "highlights_first")

    def get_download_order(self) -> str:
        """Return 'images_first' (default), 'reels_first', or 'highlights_first'."""
        order = self._load_config().get("download_order", "images_first")
        return order if order in self.VALID_ORDERS else "images_first"

    def set_download_order(self, order: str):
        if order not in self.VALID_ORDERS:
            return
        config = self._load_config()
        config["download_order"] = order
        self._save_config(config)

    def get_remember_me(self) -> bool:
        return self._load_config().get("remember_me", False)

    def get_download_dir(self) -> str:
        """Return saved custom download directory or '' for default."""
        path = str(self._load_config().get("download_dir", "") or "").strip()
        if path and os.path.isdir(path):
            return path
        return ""

    def set_download_dir(self, path: str):
        config = self._load_config()
        clean = str(path or "").strip()
        if clean:
            config["download_dir"] = clean
        else:
            config.pop("download_dir", None)
        self._save_config(config)
