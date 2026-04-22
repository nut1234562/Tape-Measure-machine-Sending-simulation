import json
import random
import sqlite3
import socket
import threading
import tkinter as tk
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import messagebox, ttk
from urllib import error, request
from urllib.parse import urlparse


APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "machine_state.db"
UBUNTU_API_HOST = "0.0.0.0"
UBUNTU_API_PORT = 8000
UBUNTU_LAN_IP = "192.168.0.100"
WINDOWS_LAN_IP = "192.168.0.101"
DEFAULT_WINDOWS_TRIGGER_URL = f"http://{WINDOWS_LAN_IP}:8001/request-data"


def detect_local_ip():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def initialize_database():
    connection = sqlite3.connect(DB_PATH)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS machine_telemetry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            machine_name TEXT NOT NULL,
            running_state TEXT NOT NULL,
            power_usage_watts REAL NOT NULL,
            recorded_at TEXT NOT NULL
        )
        """
    )

    row_count = connection.execute(
        "SELECT COUNT(*) FROM machine_telemetry"
    ).fetchone()[0]

    if row_count == 0:
        now = datetime.now(timezone.utc)
        states = ["running", "idle", "maintenance", "stopped"]
        for offset in range(20):
            recorded_at = now - timedelta(minutes=offset * 10)
            state = random.choice(states)
            power_usage = round(random.uniform(35.0, 420.0), 2)
            connection.execute(
                """
                INSERT INTO machine_telemetry
                (machine_name, running_state, power_usage_watts, recorded_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "ubuntu-machine-01",
                    state,
                    power_usage,
                    recorded_at.isoformat(),
                ),
            )

    connection.commit()
    connection.close()


def fetch_latest_machine_data():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        """
        SELECT machine_name, running_state, power_usage_watts, recorded_at
        FROM machine_telemetry
        ORDER BY recorded_at DESC
        LIMIT 1
        """
    ).fetchone()
    connection.close()

    if row is None:
        raise RuntimeError("No machine telemetry data found in the database.")

    return dict(row)


class UbuntuApiHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/machine/latest":
            self.send_error(404, "Route not found.")
            return

        payload = fetch_latest_machine_data()
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format_string, *args):
        return


class UbuntuApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Ubuntu 22 Machine Telemetry")
        self.server = None

        self.windows_trigger_url = tk.StringVar(value=DEFAULT_WINDOWS_TRIGGER_URL)
        self.ubuntu_api_url = tk.StringVar(
            value=f"http://{UBUNTU_LAN_IP}:{UBUNTU_API_PORT}/machine/latest"
        )
        self.latest_data_var = tk.StringVar()
        self.diagnostics_var = tk.StringVar(
            value="Diagnostics will appear here when a trigger attempt fails."
        )

        self._build_ui()
        self.start_api_server()
        self.refresh_latest_data()

    def _build_ui(self):
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Windows trigger URL:").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(frame, textvariable=self.windows_trigger_url, width=48).grid(
            row=0, column=1, sticky="ew", pady=(0, 8)
        )

        ttk.Label(frame, text="Ubuntu API URL:").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        ttk.Entry(frame, textvariable=self.ubuntu_api_url, width=48).grid(
            row=1, column=1, sticky="ew", pady=(0, 8)
        )

        ttk.Button(
            frame,
            text="Trigger Windows App Request",
            command=self.trigger_windows_request,
        ).grid(row=2, column=0, sticky="w", pady=(0, 12))

        ttk.Button(
            frame,
            text="Refresh Latest Database Value",
            command=self.refresh_latest_data,
        ).grid(row=2, column=1, sticky="e", pady=(0, 12))

        ttk.Label(frame, text="Latest telemetry:").grid(
            row=3, column=0, sticky="nw", padx=(0, 8)
        )
        ttk.Label(
            frame,
            textvariable=self.latest_data_var,
            relief="solid",
            anchor="w",
            justify="left",
            padding=10,
        ).grid(row=3, column=1, sticky="ew")

        ttk.Label(frame, text="Bug report / diagnostics:").grid(
            row=4, column=0, sticky="nw", padx=(0, 8), pady=(12, 0)
        )
        ttk.Label(
            frame,
            textvariable=self.diagnostics_var,
            relief="solid",
            anchor="w",
            justify="left",
            padding=10,
        ).grid(row=4, column=1, sticky="ew", pady=(12, 0))

    def start_api_server(self):
        self.server = ThreadingHTTPServer((UBUNTU_API_HOST, UBUNTU_API_PORT), UbuntuApiHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def refresh_latest_data(self):
        latest = fetch_latest_machine_data()
        self.latest_data_var.set(
            "\n".join(
                [
                    f"Machine: {latest['machine_name']}",
                    f"State: {latest['running_state']}",
                    f"Power Usage: {latest['power_usage_watts']} W",
                    f"Recorded At: {latest['recorded_at']}",
                    f"API: {self.ubuntu_api_url.get().strip()}",
                ]
            )
        )

    def trigger_windows_request(self):
        trigger_url = self.windows_trigger_url.get().strip()
        ubuntu_api_url = self.ubuntu_api_url.get().strip()
        payload = {
            "ubuntu_api_url": ubuntu_api_url
        }
        data = json.dumps(payload).encode("utf-8")
        http_request = request.Request(
            trigger_url,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json"},
        )

        try:
            with request.urlopen(http_request, timeout=5) as response:
                body = response.read().decode("utf-8")
        except error.URLError as exc:
            diagnostic_report = self.build_trigger_bug_report(
                trigger_url=trigger_url,
                ubuntu_api_url=ubuntu_api_url,
                error_text=str(exc),
            )
            self.diagnostics_var.set(diagnostic_report)
            messagebox.showerror(
                "Trigger Failed",
                f"Could not reach the Windows app.\n\n{diagnostic_report}",
            )
            return

        self.diagnostics_var.set(
            "\n".join(
                [
                    "Last trigger attempt succeeded.",
                    f"Windows receiver: {trigger_url}",
                    f"Ubuntu API sent to Windows: {ubuntu_api_url}",
                    f"Receiver response: {body}",
                ]
            )
        )
        messagebox.showinfo(
            "Trigger Sent",
            "The Windows app was asked to request data from the Ubuntu database.\n\n"
            f"Response: {body}"
        )

    def build_trigger_bug_report(self, trigger_url, ubuntu_api_url, error_text):
        parsed_windows_url = urlparse(trigger_url)
        local_ip = detect_local_ip()
        likely_causes = [
            "Windows firewall is blocking inbound TCP 8001.",
            "Ubuntu cannot route traffic to the Windows subnet.",
            "The Windows app is not listening on the expected IP or port.",
            "The Windows host IP in the trigger URL is wrong.",
        ]

        return "\n".join(
            [
                "Trigger path failed.",
                f"Ubuntu local IP: {local_ip}",
                f"Windows receiver URL: {trigger_url}",
                f"Ubuntu API URL sent in payload: {ubuntu_api_url}",
                f"Receiver host: {parsed_windows_url.hostname}",
                f"Receiver port: {parsed_windows_url.port}",
                f"Error: {error_text}",
                "Likely causes:",
                "1. " + likely_causes[0],
                "2. " + likely_causes[1],
                "3. " + likely_causes[2],
                "4. " + likely_causes[3],
                "Checks:",
                f"- On Ubuntu: curl -X POST {trigger_url} -H 'Content-Type: application/json' -d '{{}}'",
                "- On Windows: netstat -ano | findstr :8001",
                "- On Windows: ensure inbound firewall rule allows TCP 8001",
            ]
        )


def main():
    initialize_database()
    root = tk.Tk()
    app = UbuntuApp(root)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    if app.server is not None:
        app.server.shutdown()


if __name__ == "__main__":
    main()
