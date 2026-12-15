import os
import sys
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
import time
import requests

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# === Configuration (Linux Paths) ===
SESSION_ID = "तुम्हारी_सेशन_आईडी_यहाँ_डालें"
CALL_URL = "https://www.instagram.com/call/has_video/true/"

# Telegram Bot Config
TELEGRAM_BOT_TOKEN = "तुम्हारा_टेलीग्राम_बॉट_टोकन"
CHAT_ID = "तुम्हारी_चैट_आईडी"

user_agent = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)

# === Setup Selenium WebDriver ===
options = webdriver.ChromeOptions()
options.binary_location = "/usr/bin/google-chrome"
options.add_argument(f"--user-agent={user_agent}")
options.add_argument(
    "--excludeSwitches"
)  # Remove automation indicator

driver = webdriver.Chrome(options=options)


# === Login with Session ID ===
driver.get("https://www.instagram.com/")
driver.add_cookie(
    {"name": "sessionid", "value": SESSION_ID, "domain": ".instagram.com"}
)
driver.refresh()
time.sleep(3)  # Wait for cookie login


# === Navigate to the call ===
driver.get(CALL_URL)

try:
    # === Step 1: Click "Start Call" ===
    start_call_button = WebDriverWait(driver, 30).until(
        EC.element_to_be_clickable(
            (By.XPATH, "//span[text()='Start call']")
        )
    )
    start_call_button.click()
    print("[✔] Call started. Waiting for receiver...")

    # === Step 2: Wait for Receiver ===
    WebDriverWait(driver, 30).until(
        lambda d: "server_info_..."
        in d.page_source  # Adjust indicator as needed
    )
    print("[✔] Receiver joined! Audio ready.")

except Exception as call_err:
    print(f"[!] Call automation issue: {call_err}")


# === Step 3: Telegram Bot & VN Player ===
volume = 100
last_update_id = 0
audio_process = None

while True:
    try:
        # Poll Telegram Updates
        url = (
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/"
            f"getUpdates?offset={last_update_id + 1}"
        )
        response = requests.get(url).json()

        if response.get("ok") and response["result"]:
            for update in response["result"]:
                last_update_id = update["update_id"]
                msg = update.get("message", {})

                # Handle Text Commands
                if "text" in msg:
                    text = msg.get("text", "")
                    if text == "/ping":
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/"
                            "sendMessage",
                            data={
                                "chat_id": CHAT_ID,
                                "text": "Pong! Ready for calls.",
                            },
                        )
                    elif text.endswith("%"):
                        # Volume control
                        try:
                            volume = int(text.replace("%", "").strip())
                            if audio_process:
                                audio_process.terminate()  # Replay with new volume
                                audio_process = subprocess.Popen(
                                    [
                                        "mpv",
                                        "--no-video",
                                        f"--quiet",
                                        "--no-terminal",
                                        f"--volume={volume}",
                                        "--loop-file=no",
                                        saved_path,
                                    ]
                                )
                            requests.post(
                                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/"
                                "sendMessage",
                                data={
                                    "chat_id": CHAT_ID,
                                    "text": f"Volume set to {volume}%.",
                                },
                            )
                        except ValueError:
                            pass

                # Handle Voice Notes (VN)
                elif "voice" in msg:
                    file_id = msg["voice"]["file_id"]
                    file_info_url = (
                        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/"
                        f"getFile?file_id={file_id}"
                    )
                    file_path = requests.get(file_info_url).json()["result"][
                        "file_path"
                    ]
                    download_url = (
                        f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/"
                        f"{file_path}"
                    )

                    audio_data = requests.get(download_url).content
                    saved_path = f"/tmp/{file_id}.ogg"
                    with open(saved_path, "wb") as f:
                        f.write(audio_data)

                    print(f"[✔] VN downloaded: {saved_path}")

                    if audio_process:
                        audio_process.terminate()

                    # Play VN via mpv using volume
                    audio_process = subprocess.Popen(
                        [
                            "mpv",
                            "--no-video",
                            "--quiet",
                            "--no-terminal",
                            f"--volume={volume}",
                            "--loop-file=no",
                            saved_path,
                        ]
                    )

    except Exception as bot_err:
        print(f"[!] Telegram Loop Error: {bot_err}")
    time.sleep(1)


# === Step 4: Render Health Check Server ===
class HealthCheckHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")


def start_server():
    server = HTTPServer(("0.0.0.0", 8080), HealthCheckHandler)
    server.serve_forever()


threading.Thread(target=start_server, daemon=True).start()
                            
