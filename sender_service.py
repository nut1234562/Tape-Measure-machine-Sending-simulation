import copy
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import error, request


APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "sender_config.json"
LOG_PATH = APP_DIR / "sender.log"
VALUE_PLACEHOLDER = "__VALUE__"
DEFAULT_TEMPLATE_NAME = "NumberUpdate"


def _configure_logger() -> logging.Logger:
    logger = logging.getLogger("sender_service")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    )
    logger.addHandler(handler)
    logger.propagate = False
    return logger


LOGGER = _configure_logger()


@dataclass
class RetryPolicy:
    max_attempts: int = 3
    delay_seconds: float = 1.0
    backoff_multiplier: float = 1.0


@dataclass
class SenderSettings:
    server_url: str = "http://192.168.0.100:8000/command"
    http_method: str = "POST"
    headers: dict[str, str] = field(
        default_factory=lambda: {"Content-Type": "application/json"}
    )
    timeout_seconds: float = 5.0
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    active_template: str = DEFAULT_TEMPLATE_NAME


@dataclass
class AppConfig:
    settings: SenderSettings = field(default_factory=SenderSettings)
    payload_templates: dict[str, Any] = field(
        default_factory=lambda: {
            DEFAULT_TEMPLATE_NAME: {
                "msgType": "NumberUpdate",
                "payload": {"value": VALUE_PLACEHOLDER},
            }
        }
    )


@dataclass
class SendResult:
    success: bool
    request_url: str
    request_method: str
    request_body: str
    attempts: int
    status_code: int | None = None
    response_body: str = ""
    error_message: str = ""
    sent_at: str = ""
    elapsed_ms: int = 0


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as config_file:
        return json.load(config_file)


def _coerce_headers(headers: Any) -> dict[str, str]:
    if not isinstance(headers, dict):
        raise ValueError("Headers must be a JSON object.")
    return {str(key): str(value) for key, value in headers.items()}


def _coerce_retry_policy(payload: Any) -> RetryPolicy:
    if not isinstance(payload, dict):
        raise ValueError("Retry policy must be a JSON object.")
    return RetryPolicy(
        max_attempts=max(1, int(payload.get("max_attempts", 3))),
        delay_seconds=max(0.0, float(payload.get("delay_seconds", 1.0))),
        backoff_multiplier=max(1.0, float(payload.get("backoff_multiplier", 1.0))),
    )


def _parse_config(raw_config: dict[str, Any]) -> AppConfig:
    settings_payload = raw_config.get("settings", {})
    templates = raw_config.get("payload_templates", {})
    if not isinstance(templates, dict) or not templates:
        raise ValueError("Payload templates must be a non-empty JSON object.")

    settings = SenderSettings(
        server_url=str(settings_payload.get("server_url", SenderSettings.server_url)),
        http_method=str(settings_payload.get("http_method", "POST")).upper(),
        headers=_coerce_headers(
            settings_payload.get("headers", {"Content-Type": "application/json"})
        ),
        timeout_seconds=max(0.1, float(settings_payload.get("timeout_seconds", 5.0))),
        retry_policy=_coerce_retry_policy(settings_payload.get("retry_policy", {})),
        active_template=str(
            settings_payload.get("active_template", DEFAULT_TEMPLATE_NAME)
        ),
    )

    if settings.active_template not in templates:
        raise ValueError(
            f"Active template '{settings.active_template}' does not exist in payload_templates."
        )

    return AppConfig(settings=settings, payload_templates=templates)


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    if not path.exists():
        config = AppConfig()
        save_config(config, path)
        return config
    return _parse_config(_read_json(path))


def save_config(config: AppConfig, path: Path = CONFIG_PATH) -> None:
    payload = {
        "settings": {
            "server_url": config.settings.server_url,
            "http_method": config.settings.http_method,
            "headers": config.settings.headers,
            "timeout_seconds": config.settings.timeout_seconds,
            "retry_policy": asdict(config.settings.retry_policy),
            "active_template": config.settings.active_template,
        },
        "payload_templates": config.payload_templates,
    }
    with path.open("w", encoding="utf-8") as config_file:
        json.dump(payload, config_file, indent=2)


def render_payload_template(template: Any, value: int) -> Any:
    if template == VALUE_PLACEHOLDER:
        return value
    if isinstance(template, list):
        return [render_payload_template(item, value) for item in template]
    if isinstance(template, dict):
        return {
            key: render_payload_template(item, value)
            for key, item in template.items()
        }
    return copy.deepcopy(template)


class HttpSenderService:
    def __init__(self, config_path: Path = CONFIG_PATH):
        self.config_path = Path(config_path)
        self.config = load_config(self.config_path)

    def reload_config(self) -> AppConfig:
        self.config = load_config(self.config_path)
        return self.config

    def save_config(self, config: AppConfig) -> None:
        save_config(config, self.config_path)
        self.config = config

    def build_request_payload(
        self,
        value: int,
        template_name: str | None = None,
    ) -> tuple[SenderSettings, str]:
        settings = self.config.settings
        selected_template = template_name or settings.active_template
        if selected_template not in self.config.payload_templates:
            raise ValueError(f"Unknown payload template: {selected_template}")

        payload = render_payload_template(
            self.config.payload_templates[selected_template],
            value,
        )
        return settings, json.dumps(payload)

    def send_value(
        self,
        value: int,
        *,
        server_url: str | None = None,
        template_name: str | None = None,
    ) -> SendResult:
        settings, request_body = self.build_request_payload(value, template_name)
        request_url = (server_url or settings.server_url).strip()
        if not request_url:
            raise ValueError("Server URL cannot be empty.")

        method = settings.http_method.upper()
        if method != "POST":
            raise ValueError("This sender currently supports JSON POST only.")

        attempts_allowed = settings.retry_policy.max_attempts
        start_time = time.monotonic()
        sent_at = datetime.now().astimezone().isoformat(timespec="seconds")
        last_error = ""
        last_status = None
        last_response = ""

        for attempt in range(1, attempts_allowed + 1):
            result = self._send_once(
                url=request_url,
                method=method,
                body=request_body,
                headers=settings.headers,
                timeout_seconds=settings.timeout_seconds,
                attempt=attempt,
            )
            if result.success:
                result.elapsed_ms = int((time.monotonic() - start_time) * 1000)
                result.sent_at = sent_at
                return result

            last_error = result.error_message
            last_status = result.status_code
            last_response = result.response_body

            if attempt < attempts_allowed:
                delay = settings.retry_policy.delay_seconds * (
                    settings.retry_policy.backoff_multiplier ** (attempt - 1)
                )
                LOGGER.info(
                    "retry_scheduled attempt=%s delay_seconds=%s url=%s",
                    attempt,
                    delay,
                    request_url,
                )
                time.sleep(delay)

        return SendResult(
            success=False,
            request_url=request_url,
            request_method=method,
            request_body=request_body,
            attempts=attempts_allowed,
            status_code=last_status,
            response_body=last_response,
            error_message=last_error,
            sent_at=sent_at,
            elapsed_ms=int((time.monotonic() - start_time) * 1000),
        )

    def _send_once(
        self,
        *,
        url: str,
        method: str,
        body: str,
        headers: dict[str, str],
        timeout_seconds: float,
        attempt: int,
    ) -> SendResult:
        http_request = request.Request(
            url,
            data=body.encode("utf-8"),
            method=method,
            headers=headers,
        )

        try:
            with request.urlopen(http_request, timeout=timeout_seconds) as response:
                status_code = response.getcode()
                response_body = response.read().decode("utf-8", errors="replace")
        except error.HTTPError as exc:
            status_code = exc.code
            response_body = exc.read().decode("utf-8", errors="replace")
            error_message = f"Server returned HTTP {status_code}."
            self._log_attempt(
                attempt,
                url,
                method,
                body,
                status_code,
                response_body,
                error_message,
            )
            return SendResult(
                success=False,
                request_url=url,
                request_method=method,
                request_body=body,
                attempts=attempt,
                status_code=status_code,
                response_body=response_body,
                error_message=error_message,
            )
        except error.URLError as exc:
            error_message = f"Network error: {exc.reason}"
            self._log_attempt(
                attempt,
                url,
                method,
                body,
                None,
                "",
                error_message,
            )
            return SendResult(
                success=False,
                request_url=url,
                request_method=method,
                request_body=body,
                attempts=attempt,
                error_message=error_message,
            )

        self._log_attempt(
            attempt,
            url,
            method,
            body,
            status_code,
            response_body,
            "",
        )
        return SendResult(
            success=True,
            request_url=url,
            request_method=method,
            request_body=body,
            attempts=attempt,
            status_code=status_code,
            response_body=response_body,
        )

    def _log_attempt(
        self,
        attempt: int,
        url: str,
        method: str,
        body: str,
        status_code: int | None,
        response_body: str,
        error_message: str,
    ) -> None:
        LOGGER.info(
            json.dumps(
                {
                    "attempt": attempt,
                    "request_url": url,
                    "request_method": method,
                    "request_body": body,
                    "status_code": status_code,
                    "response_body": response_body,
                    "error_message": error_message,
                }
            )
        )
