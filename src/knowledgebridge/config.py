"""Load local shared settings; hosted deployments use App Service environment variables."""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

SOURCE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SOURCE_ROOT.parent

SHARED_KEYS = (
    "AZURE_DEVOPS_ORGANIZATION",
    "AZURE_DEVOPS_PROJECT",
    "AZURE_DEVOPS_REPOSITORY",
    "AZURE_DEVOPS_PAT",
    "AZURE_DEVOPS_BRANCH",
    "SOURCE_REPOSITORIES_JSON",
    "MCP_TENANT_ID",
    "MCP_API_ID",
    "MCP_CLIENT_ID",
)


def load_shared_config(path: Path | None = None) -> None:
    """Use sharedconf.json locally without overriding explicit environment variables."""
    config_path = path if path is not None else PROJECT_ROOT / "sharedconf.json"
    if not config_path.is_file():
        return
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict):
        raise ValueError("sharedconf.json must contain a JSON object.")
    for key in SHARED_KEYS:
        if key not in config:
            continue
        if key == "SOURCE_REPOSITORIES_JSON" and isinstance(config[key], dict):
            os.environ.setdefault(key, json.dumps(config[key]))
            continue
        if not isinstance(config[key], str):
            raise ValueError(f"Shared setting {key} must be a string.")
        os.environ.setdefault(key, config[key])


def load_local_env() -> None:
    """Load src/.env without overriding explicit environment variables."""
    load_dotenv(SOURCE_ROOT / ".env", encoding="utf-8-sig")
