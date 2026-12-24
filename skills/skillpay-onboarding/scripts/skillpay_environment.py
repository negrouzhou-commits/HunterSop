"""Load the environment selected when the merged Skill was packaged."""

import json
from pathlib import Path
from string import Formatter
from urllib.parse import urlsplit

ENVIRONMENTS = ("pre", "prod")
URL_FIELDS = (
    "purchase_base_url", "gateway_base_url", "auth_h5_url", "product_h5_url",
    "cli_auth_url", "skill_list_url", "telemetry_base_url",
)
LOGIN_URL_FIELDS = ("auth_h5_url", "cli_auth_url")
CONFIG_DIRECTORY = Path(__file__).resolve().parents[1] / "config"


def load_environment(path=None):
    """Use the packaged config; an unbuilt source checkout defaults to prod."""
    if path is None:
        path = CONFIG_DIRECTORY / "environment.json"
        if not path.exists():
            path = CONFIG_DIRECTORY / "prod.json"
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("environment") not in ENVIRONMENTS:
        raise ValueError("Invalid SkillPay environment configuration")
    for key in URL_FIELDS:
        value = config.get(key)
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError("Missing or invalid environment URL: " + key)
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.fragment):
            raise ValueError("Environment URL must be an absolute HTTPS URL: " + key)
        fields = {field for _, field, _, _ in Formatter().parse(value) if field is not None}
        expected = {"deviceId", "loginUUid"} if key in LOGIN_URL_FIELDS else set()
        if fields != expected:
            raise ValueError("Invalid environment URL placeholders: " + key)
    return config
