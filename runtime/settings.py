from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from runtime.browser_runtime import normalize_browser_name
from runtime.types import RuntimeSettings


class SettingsManager:
    def __init__(
        self,
        config_path: str = "config.yaml",
        overrides_path: str = "data/settings.json",
    ):
        self.config_path = Path(config_path)
        self.overrides_path = Path(overrides_path)
        self.overrides_path.parent.mkdir(parents=True, exist_ok=True)
        self._base_config = self._load_yaml()
        self._overrides = self._load_overrides()
        self._settings = self._build_runtime_settings()

    def _load_yaml(self) -> dict[str, Any]:
        with open(self.config_path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    def _load_overrides(self) -> dict[str, Any]:
        if not self.overrides_path.exists():
            return {}
        try:
            return json.loads(self.overrides_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _build_runtime_settings(self) -> RuntimeSettings:
        features = self._base_config.get("features", {})
        voice_cfg = self._base_config.get("voice", {})
        browser_cfg = self._base_config.get("browser", {})
        limits_cfg = self._base_config.get("limits", {})
        telegram_cfg = self._base_config.get("telegram", {})

        settings = RuntimeSettings(
            voice_input_enabled=features.get("voice_input", True),
            voice_output_enabled=features.get("voice_output", True),
            wake_word_enabled=voice_cfg.get("load_on_startup", True),
            vision_enabled=features.get("vision", True),
            browser_headless=browser_cfg.get("headless", False),
            preferred_browser=browser_cfg.get("default_browser", "chromium"),
            browser_runtime_mode=browser_cfg.get("runtime_mode", "hybrid"),
            always_on_top=True,
            telegram_enabled=telegram_cfg.get("enabled", False),
            autonomy_mode="full_auto",
            risk_policy="guarded",
            session_cost_limit_usd=float(limits_cfg.get("session_cost_limit_usd", 2.0)),
        )

        for key, value in self._overrides.items():
            if hasattr(settings, key):
                settings = replace(settings, **{key: value})
        return self._sanitize(settings)

    def _sanitize(self, settings: RuntimeSettings) -> RuntimeSettings:
        if not settings.voice_input_enabled:
            settings = replace(settings, wake_word_enabled=False)
        settings = replace(settings, preferred_browser=normalize_browser_name(settings.preferred_browser))
        runtime_mode = (settings.browser_runtime_mode or "hybrid").strip().lower()
        if runtime_mode not in {"native", "native_first", "hybrid", "browser_use_first", "browser_semantic_assist"}:
            runtime_mode = "hybrid"
        settings = replace(settings, browser_runtime_mode=runtime_mode)
        return settings

    def get_base_config(self) -> dict[str, Any]:
        return self._base_config

    def get_runtime_settings(self) -> RuntimeSettings:
        return replace(self._sanitize(self._settings))

    def get_telegram_config(self) -> dict[str, Any]:
        telegram_cfg = dict(self._base_config.get("telegram", {}))
        telegram_cfg["enabled"] = self._settings.telegram_enabled
        return telegram_cfg

    def update_runtime_setting(self, key: str, value: Any) -> RuntimeSettings:
        if not hasattr(self._settings, key):
            raise KeyError(f"Unknown runtime setting: {key}")
        setattr(self._settings, key, value)
        if key == "voice_input_enabled" and not value:
            setattr(self._settings, "wake_word_enabled", False)
            self._overrides["wake_word_enabled"] = False
        self._overrides[key] = value
        self.overrides_path.write_text(
            json.dumps(self._overrides, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.get_runtime_settings()
