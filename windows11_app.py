import json
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, scrolledtext, ttk

from sender_service import AppConfig, HttpSenderService, SenderSettings


class WindowsSenderApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Windows LAN HTTP Sender")
        self.service = HttpSenderService()
        self.config = self.service.config

        self.server_url = tk.StringVar(value=self.config.settings.server_url)
        self.numeric_value = tk.StringVar(value="123")
        self.http_method = tk.StringVar(value=self.config.settings.http_method)
        self.timeout_seconds = tk.StringVar(
            value=str(self.config.settings.timeout_seconds)
        )
        self.retry_attempts = tk.StringVar(
            value=str(self.config.settings.retry_policy.max_attempts)
        )
        self.retry_delay = tk.StringVar(
            value=str(self.config.settings.retry_policy.delay_seconds)
        )
        self.backoff_multiplier = tk.StringVar(
            value=str(self.config.settings.retry_policy.backoff_multiplier)
        )
        self.active_template = tk.StringVar(value=self.config.settings.active_template)
        self.response_status = tk.StringVar(value="No request sent yet.")
        self.last_sent_timestamp = tk.StringVar(value="Not sent yet.")
        self.headers_text = None
        self.response_body = None
        self.template_text = None

        self._build_ui()
        self._load_text_views()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(2, weight=1)

        test_frame = ttk.LabelFrame(frame, text="Test Send", padding=12)
        test_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        test_frame.columnconfigure(1, weight=1)

        ttk.Label(test_frame, text="Server URL:").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(test_frame, textvariable=self.server_url, width=54).grid(
            row=0, column=1, sticky="ew", pady=(0, 8)
        )

        ttk.Label(test_frame, text="Numeric value:").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(test_frame, textvariable=self.numeric_value, width=18).grid(
            row=1, column=1, sticky="w", pady=(0, 8)
        )

        ttk.Button(test_frame, text="Send", command=self.send_value).grid(
            row=2, column=0, sticky="w", pady=(0, 8)
        )

        ttk.Label(test_frame, text="Response status:").grid(
            row=3, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        ttk.Label(
            test_frame,
            textvariable=self.response_status,
            relief="solid",
            anchor="w",
            justify="left",
            padding=8,
        ).grid(row=3, column=1, sticky="ew", pady=(0, 8))

        ttk.Label(test_frame, text="Response body:").grid(
            row=4, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        self.response_body = scrolledtext.ScrolledText(
            test_frame, width=48, height=10, wrap="word"
        )
        self.response_body.grid(row=4, column=1, sticky="nsew", pady=(0, 8))
        self.response_body.configure(state="disabled")
        test_frame.rowconfigure(4, weight=1)

        ttk.Label(test_frame, text="Last sent:").grid(
            row=5, column=0, sticky="w", padx=(0, 8)
        )
        ttk.Label(test_frame, textvariable=self.last_sent_timestamp).grid(
            row=5, column=1, sticky="w"
        )

        settings_frame = ttk.LabelFrame(frame, text="Settings", padding=12)
        settings_frame.grid(row=0, column=1, sticky="nsew", pady=(0, 8))
        settings_frame.columnconfigure(1, weight=1)
        settings_frame.rowconfigure(7, weight=1)

        ttk.Label(settings_frame, text="HTTP method:").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Combobox(
            settings_frame,
            textvariable=self.http_method,
            values=["POST"],
            state="readonly",
            width=16,
        ).grid(row=0, column=1, sticky="w", pady=(0, 8))

        ttk.Label(settings_frame, text="Timeout (seconds):").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(settings_frame, textvariable=self.timeout_seconds, width=18).grid(
            row=1, column=1, sticky="w", pady=(0, 8)
        )

        ttk.Label(settings_frame, text="Retry attempts:").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(settings_frame, textvariable=self.retry_attempts, width=18).grid(
            row=2, column=1, sticky="w", pady=(0, 8)
        )

        ttk.Label(settings_frame, text="Retry delay (seconds):").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(settings_frame, textvariable=self.retry_delay, width=18).grid(
            row=3, column=1, sticky="w", pady=(0, 8)
        )

        ttk.Label(settings_frame, text="Backoff multiplier:").grid(
            row=4, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(settings_frame, textvariable=self.backoff_multiplier, width=18).grid(
            row=4, column=1, sticky="w", pady=(0, 8)
        )

        ttk.Label(settings_frame, text="Payload template:").grid(
            row=5, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.template_selector = ttk.Combobox(
            settings_frame,
            textvariable=self.active_template,
            state="readonly",
            width=24,
        )
        self.template_selector.grid(row=5, column=1, sticky="w", pady=(0, 8))

        ttk.Label(settings_frame, text="Headers (JSON):").grid(
            row=6, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        self.headers_text = scrolledtext.ScrolledText(
            settings_frame, width=36, height=6, wrap="word"
        )
        self.headers_text.grid(row=6, column=1, sticky="nsew", pady=(0, 8))

        ttk.Label(settings_frame, text="Template body (JSON):").grid(
            row=7, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        self.template_text = scrolledtext.ScrolledText(
            settings_frame, width=36, height=10, wrap="word"
        )
        self.template_text.grid(row=7, column=1, sticky="nsew", pady=(0, 8))

        button_frame = ttk.Frame(settings_frame)
        button_frame.grid(row=8, column=0, columnspan=2, sticky="w")
        ttk.Button(button_frame, text="Load Settings", command=self.reload_settings).grid(
            row=0, column=0, padx=(0, 8)
        )
        ttk.Button(button_frame, text="Save Settings", command=self.save_settings).grid(
            row=0, column=1
        )

        self.template_selector.bind("<<ComboboxSelected>>", self.on_template_selected)

    def _load_text_views(self) -> None:
        self.template_selector["values"] = list(self.config.payload_templates.keys())
        if self.active_template.get() not in self.config.payload_templates:
            self.active_template.set(next(iter(self.config.payload_templates)))

        self._set_text(
            self.headers_text,
            json.dumps(self.config.settings.headers, indent=2),
        )
        self._load_active_template_body()

    def _load_active_template_body(self) -> None:
        template_name = self.active_template.get()
        template = self.config.payload_templates.get(template_name, {})
        self._set_text(self.template_text, json.dumps(template, indent=2))

    def _set_text(self, widget: scrolledtext.ScrolledText, content: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="normal")

    def _get_text(self, widget: scrolledtext.ScrolledText) -> str:
        return widget.get("1.0", "end").strip()

    def on_template_selected(self, _event=None) -> None:
        self._load_active_template_body()

    def build_config_from_form(self) -> AppConfig:
        template_name = self.active_template.get().strip()
        if not template_name:
            raise ValueError("Active payload template cannot be empty.")

        headers = json.loads(self._get_text(self.headers_text) or "{}")
        template_body = json.loads(self._get_text(self.template_text) or "{}")
        payload_templates = dict(self.config.payload_templates)
        payload_templates[template_name] = template_body

        settings = SenderSettings(
            server_url=self.server_url.get().strip(),
            http_method=self.http_method.get().strip().upper(),
            headers={str(key): str(value) for key, value in headers.items()},
            timeout_seconds=float(self.timeout_seconds.get().strip()),
            retry_policy=self.config.settings.retry_policy.__class__(
                max_attempts=max(1, int(self.retry_attempts.get().strip())),
                delay_seconds=max(0.0, float(self.retry_delay.get().strip())),
                backoff_multiplier=max(1.0, float(self.backoff_multiplier.get().strip())),
            ),
            active_template=template_name,
        )
        return AppConfig(settings=settings, payload_templates=payload_templates)

    def reload_settings(self) -> None:
        try:
            self.config = self.service.reload_config()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            messagebox.showerror("Load Failed", str(exc))
            return

        self.server_url.set(self.config.settings.server_url)
        self.http_method.set(self.config.settings.http_method)
        self.timeout_seconds.set(str(self.config.settings.timeout_seconds))
        self.retry_attempts.set(str(self.config.settings.retry_policy.max_attempts))
        self.retry_delay.set(str(self.config.settings.retry_policy.delay_seconds))
        self.backoff_multiplier.set(
            str(self.config.settings.retry_policy.backoff_multiplier)
        )
        self.active_template.set(self.config.settings.active_template)
        self._load_text_views()
        self.response_status.set("Settings reloaded.")

    def save_settings(self) -> None:
        try:
            self.config = self.build_config_from_form()
            self.service.save_config(self.config)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            messagebox.showerror("Save Failed", f"Invalid settings: {exc}")
            return

        self.template_selector["values"] = list(self.config.payload_templates.keys())
        self.response_status.set("Settings saved.")

    def send_value(self) -> None:
        try:
            value = int(self.numeric_value.get().strip())
        except ValueError:
            messagebox.showerror("Invalid Number", "Enter a valid integer value.")
            return

        try:
            self.config = self.build_config_from_form()
            self.service.save_config(self.config)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            messagebox.showerror("Invalid Settings", f"Cannot send with current settings: {exc}")
            return

        self.response_status.set("Sending...")
        self._set_response_body("")
        threading.Thread(target=self._send_worker, args=(value,), daemon=True).start()

    def _send_worker(self, value: int) -> None:
        result = self.service.send_value(value, server_url=self.server_url.get().strip())
        self.root.after(0, lambda: self._apply_send_result(result))

    def _apply_send_result(self, result) -> None:
        if result.success:
            status_text = (
                f"Success after {result.attempts} attempt(s). HTTP {result.status_code}."
            )
        else:
            status_text = (
                f"Failed after {result.attempts} attempt(s). {result.error_message}"
            )
            if result.status_code is not None:
                status_text += f" Status: {result.status_code}."

        self.response_status.set(status_text)
        self._set_response_body(result.response_body or result.error_message)
        self.last_sent_timestamp.set(result.sent_at or datetime.now().isoformat())

    def _set_response_body(self, text: str) -> None:
        self.response_body.configure(state="normal")
        self.response_body.delete("1.0", "end")
        self.response_body.insert("1.0", text)
        self.response_body.configure(state="disabled")


def main() -> None:
    root = tk.Tk()
    root.geometry("1100x720")
    WindowsSenderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
