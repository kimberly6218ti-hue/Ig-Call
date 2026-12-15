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
SESSION_ID = "72519040676%3ABo4L0LPmiAtpjH%3A21%3AAYmq7CkyJtdxGf4Ch-RhRSWAHCmz95FEkSk0Txrjrw"
CALL_URL = "https://www.instagram.com/call/has_video=false&ig_thread_id=YOUR_THREAD_ID"

# Telegram Bot Config
TELEGRAM_BOT_TOKEN = "9033427906:AAEi4FmXHNVZzfH1nENbvXSqJQQdI5Ow5VI"
CHAT_ID = "7353293313"

user_agent = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)

# === Setup Selenium WebDriver with Headless Chromium ===
options = webdriver.ChromeOptions()
options.binary_location = "/usr/bin/chromium"
options.add_argument("--headless=new")
options.add_argument("--no-sandbox")
options.add_argument("--disable-dev-shm-usage")
options.add_argument("--disable-gpu")
options.add_argument("--window-size=1280,800")
options.add_argument(f"--user-agent={user_agent}")
options.add_experimental_option("excludeSwitches", ["enable-automation"])

driver = webdriver.Chrome(options=options)

# === Login with Session ID ===
driver.get("https://www.instagram.com/")
driver.add_cookie({"name": "sessionid", "value": SESSION_ID, "domain": ".instagram.com"})
driver.refresh()
time.sleep(3)

# === Navigate to call ===
driver.get(CALL_URL)

try:
    # Step 1: Click "Start call" button
    start_call_button = WebDriverWait(driver, 20).until(
        EC.element_to_be_clickable((By.XPATH, "//span[text()='Start call']"))
    )
    start_call_button.click()
    print("[✓] Call started. Waiting for redirect...")

    # Step 2: Wait for Instagram to redirect with call session data
    WebDriverWait(driver, 30).until(lambda d: "server_info_data=" in d.current_url)
    print("[✓] Redirected to call URL.")

    # Step 3: Wait until the +1 participant indicator appears
    WebDriverWait(driver, 60).until(
        EC.presence_of_element_located((By.XPATH, "//div[contains(text(), '+1')]"))
    )
    print("[✓] Receiver joined! Telegram bot active.")
except Exception as e:
    print(f"[!] Setup error: {e}")

# === HTTP Server for Render Health Check ===
def run_server():
    server_address = ("", int(os.environ.get("PORT", 10000)))
    httpd = HTTPServer(server_address, BaseHTTPRequestHandler)
    httpd.serve_forever()

threading.Thread(target=run_server, daemon=True).start()

# === Telegram Bot & VN Playback Loop ===
volume = 100
last_update_id = 0
audio_process = None

while True:
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates?offset={last_update_id + 1}"
        response = requests.get(url, timeout=10).json()

        if response.get("ok") and response.get("result"):
            for update in response["result"]:
                last_update_id = update["update_id"]
                msg = update.get("message", {})

                if "text" in msg:
                    text = msg["text"]
                    if text.startswith("/vol"):
                        try:
                            volume = int(text.split(" ")[1])
                            print(f"[✓] Volume updated to {volume}%")
                        except ValueError:
                            pass

                    elif text == "/ping":
                        requests.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", data={"chat_id": CHAT_ID, "text": "Pong!"})

                    elif text == "/call":
                        driver.get(CALL_URL)
                        requests.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", data={"chat_id": CHAT_ID, "text": "Call URL opened!"})

                elif "voice" in msg:
                    file_id = msg["voice"]["file_id"]
                    file_info = requests.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getFile?file_id={file_id}").json()
                    file_path = file_info["result"]["file_path"]

                    download_url = f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}"
                    audio_data = requests.get(download_url).content

                    saved_path = "/tmp/temp_vn.ogg"
                    with open(saved_path, "wb") as f:
                        f.write(audio_data)

                    print(f"[✓] VN downloaded. Playing at volume {volume}%...")

                    if audio_process and audio_process.poll() is None:
                        audio_process.terminate()

                    audio_process = subprocess.Popen([
                        "mpv",
                        "--no-video",
                        "--quiet",
                        "--no-terminal",
                        "--vo=null",
                        f"--volume={volume}",
                        "--loop-file=no",
                        saved_path
                    ])

    except Exception as bot_err:
        print(f"[!] Telegram Loop Error: {bot_err}")
        time.sleep(1)
    
