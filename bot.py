import os
import re
import json
import time
import shutil
import socket
import logging
import tempfile
import subprocess
import requests
from openai import OpenAI
from playwright.sync_api import sync_playwright

# =====================================================================
# TOP CONFIGURATION — SESSION ID, ALLOWED USERS, GC THREADS & KEYS
# =====================================================================
SESSION_ID = os.getenv(
    "SESSION_ID",
    "80440208283%3AjOnj3fIYi3KDoS%3A22%3AAYmozTwBjUHNe4JoMae0tcPMzJ-00JhbCLbD5SBVZA",
).strip()

# ONLY usernames listed line by line below (without '@', lowercase) can use commands or AI.
# Add more lines below anytime to allow additional friends.
ALLOWED_USERNAMES = {
    u.strip().lstrip("@").lower()
    for u in [
        "itzalone5106",
        "lz2a6",
    ]
    + [x.strip().lstrip("@").lower() for x in os.getenv("ALLOWED_USERNAMES", "").split(",") if x.strip()]
    if u and u.strip()
}

OWNER_USERNAME = os.getenv("OWNER_USERNAME", "itzalone5106").strip().lstrip("@").lower()
BOT_MENTION_TAG = os.getenv("BOT_MENTION_TAG", "𝐕𝐄𝐄𝐑").strip().lstrip("@").lower()

GC_THREAD_IDS = [
    "𝟮𝟱𝟭𝟵𝟯𝟳𝟲𝟴𝟲𝟴𝟱𝟱𝟯𝟯𝟮𝟯",
]

# OpenAI Multi-Key Rotation (comma-separated in OPENAI_API_KEYS env or fallback to default key)
_env_keys = [k.strip() for k in os.getenv("OPENAI_API_KEYS", "").split(",") if k.strip()]
OPENAI_API_KEYS = _env_keys
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

SAAVN_API_BASES = [
    b.strip().rstrip("/")
    for b in [
        os.getenv("SAAVN_API_BASE", ""),
        "https://saavn.dev/api",
        "https://saavn.sumit.co/api",
        "https://jiosaavn-api-privatecvc2.vercel.app",
    ]
    if b and b.strip()
]

DESKTOP_USER_AGENT = os.getenv(
    "USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/137.0.0.0 Safari/537.36",
)
# =====================================================================

DEFAULT_VOLUME = 100
MIN_VOLUME = 0
MAX_VOLUME = 250
POLL_INTERVAL = 0.8
PERSISTENT_PROFILE_DIR = os.getenv("𝐕𝐄𝐄𝐑_PROFILE_DIR", "/tmp/𝐕𝐄𝐄𝐑_browser_profile")
MPV_IPC_SOCKET = "/tmp/𝐕𝐄𝐄𝐑_mpv.sock"

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("𝐕𝐄𝐄𝐑-gc-bot")

pw = None
context = None
page = None
call_page = None

mpv_proc = None
current_volume = DEFAULT_VOLUME
current_song = None
current_stream_url = None
is_looping = False
is_paused = False
is_call_active = False
active_thread_idx = 0
last_seen_event_key = None

ai_enabled_threads = set()
chat_history_by_thread = {}
current_key_idx = 0
key_cooldown_map = {}

ABUSE_PATTERNS = re.compile(
    r"\b(bc|mc|bhenchod|madarchod|chutiya|gandu|randi|harami|kamina|kutta|saala|fuck|fucking|bitch|asshole|bastard|slut|whore|nigger|porn|nude|sex|kill yourself|suicide)\b",
    re.IGNORECASE,
)


def to_𝐕𝐄𝐄𝐑_bold(text: str) -> str:
    """Convert ASCII letters and digits into bold mathematical sans-serif 𝐕𝐄𝐄𝐑 font."""
    result = []
    for ch in text:
        code = ord(ch)
        if 65 <= code <= 90:
            result.append(chr(0x1D5D4 + (code - 65)))
        elif 97 <= code <= 122:
            result.append(chr(0x1D5EE + (code - 97)))
        elif 48 <= code <= 57:
            result.append(chr(0x1D7EC + (code - 48)))
        else:
            result.append(ch)
    return "".join(result)


def _is_xvfb_running() -> bool:
    check = subprocess.run(
        ["pgrep", "-f", "Xvfb"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return check.returncode == 0


def setup_virtual_audio_and_display() -> None:
    """Ensure DISPLAY is set, Xvfb is alive, and PulseAudio virtual sinks exist."""
    display_val = os.environ.get("DISPLAY") or ":99"
    os.environ["DISPLAY"] = display_val
    disp_num = display_val if display_val.startswith(":") else f":{display_val}"

    subprocess.run(["rm", "-f", "/tmp/.X*-lock"], check=False)

    if not _is_xvfb_running():
        logger.info("Starting Xvfb on %s...", disp_num)
        subprocess.Popen(
            ["Xvfb", disp_num, "-screen", "0", "1280x720x24", "-ac"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(15):
            time.sleep(0.15)
            if _is_xvfb_running():
                break

    subprocess.run(["pulseaudio", "--kill"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.25)
    subprocess.Popen(
        ["pulseaudio", "--start", "--exit-idle-time=-1", "--log-level=error"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(0.5)

    subprocess.run(
        [
            "pactl",
            "load-module",
            "module-null-sink",
            "sink_name=VirtualSpeaker",
            "sink_properties=device.description=VirtualSpeaker",
        ],
        check=False,
    )
    subprocess.run(
        [
            "pactl",
            "load-module",
            "module-remap-source",
            "master=VirtualSpeaker.monitor",
            "source_name=VirtualMic",
            "source_properties=device.description=VirtualMic",
        ],
        check=False,
    )
    subprocess.run(["pactl", "set-default-sink", "VirtualSpeaker"], check=False)
    subprocess.run(["pactl", "set-default-source", "VirtualMic"], check=False)
    logger.info("DISPLAY=%s, VirtualSpeaker & VirtualMic ready.", os.environ["DISPLAY"])


def _mpv_ipc_command(cmd_list: list) -> bool:
    """Send live JSON IPC command to running mpv process without restarting audio."""
    if not mpv_proc or mpv_proc.poll() is not None:
        return False
    if not os.path.exists(MPV_IPC_SOCKET):
        return False
    try:
        payload = (json.dumps({"command": cmd_list}) + "\n").encode("utf-8")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(1.0)
            sock.connect(MPV_IPC_SOCKET)
            sock.sendall(payload)
            sock.recv(1024)
        return True
    except Exception as exc:
        logger.debug("MPV IPC send error: %s", exc)
        return False


def stop_audio() -> None:
    """Stop active mpv stream cleanly."""
    global mpv_proc, is_looping, is_paused
    is_looping = False
    is_paused = False
    if mpv_proc and mpv_proc.poll() is None:
        _mpv_ipc_command(["quit"])
        try:
            mpv_proc.wait(timeout=1.0)
        except Exception:
            pass
        if mpv_proc.poll() is None:
            mpv_proc.terminate()
            try:
                mpv_proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                mpv_proc.kill()
    mpv_proc = None
    if os.path.exists(MPV_IPC_SOCKET):
        try:
            os.remove(MPV_IPC_SOCKET)
        except Exception:
            pass


def play_stream_in_call(url: str, volume: int, loop: bool = False) -> None:
    """Play song stream directly into VirtualSpeaker -> VirtualMic with IPC control."""
    global mpv_proc, current_volume, is_looping, is_paused
    stop_audio()

    vol = max(MIN_VOLUME, min(MAX_VOLUME, int(volume)))
    current_volume = vol
    is_looping = loop
    is_paused = False

    env = os.environ.copy()
    env["PULSE_SINK"] = "VirtualSpeaker"

    cmd = [
        "mpv",
        "--no-video",
        "--vo=null",
        "--quiet",
        "--no-terminal",
        "--ao=pulse",
        f"--input-ipc-server={MPV_IPC_SOCKET}",
        f"--volume={vol}",
        f"--volume-max={MAX_VOLUME}",
        f"--loop-file={'inf' if loop else 'no'}",
        "--cache=yes",
        "--cache-secs=30",
        "--demuxer-readahead-secs=30",
        "--audio-buffer=0.2",
        url,
    ]
    mpv_proc = subprocess.Popen(cmd, env=env)
    logger.info("Call Audio MPV started | volume=%s%% | loop=%s", vol, loop)


def set_volume(target_vol: int) -> int:
    """Update live mpv volume (0-250) without restarting the song."""
    global current_volume
    current_volume = max(MIN_VOLUME, min(MAX_VOLUME, int(target_vol)))
    _mpv_ipc_command(["set_property", "volume", current_volume])
    return current_volume


def pause_audio() -> bool:
    """Pause active song at current timestamp."""
    global is_paused
    if mpv_proc and mpv_proc.poll() is None:
        if _mpv_ipc_command(["set_property", "pause", True]):
            is_paused = True
            return True
    return False


def resume_audio() -> bool:
    """Resume paused song from the exact stopped point."""
    global is_paused
    if mpv_proc and mpv_proc.poll() is None:
        if _mpv_ipc_command(["set_property", "pause", False]):
            is_paused = False
            return True
    return False


def _extract_from_saavn_payload(payload: dict, fallback_query: str):
    if not isinstance(payload, dict):
        return None, None

    data_obj = payload.get("data", payload)
    results = []
    if isinstance(data_obj, dict):
        results = data_obj.get("results") or []
    elif isinstance(data_obj, list):
        results = data_obj

    if not results:
        return None, None

    song = results[0] if isinstance(results[0], dict) else {}
    name = song.get("name") or song.get("title") or song.get("song") or fallback_query
    artists_raw = song.get("artists", {})
    artist_names = ""
    if isinstance(artists_raw, dict):
        primary = artists_raw.get("primary", [])
        artist_names = ", ".join(a.get("name", "") for a in primary if isinstance(a, dict) and a.get("name"))
    elif isinstance(song.get("primaryArtists"), str):
        artist_names = song.get("primaryArtists")
    elif isinstance(song.get("singers"), str):
        artist_names = song.get("singers")

    title = f"{name} - {artist_names}" if artist_names else str(name)

    urls = song.get("downloadUrl") or song.get("download_url") or song.get("media_url") or []
    if isinstance(urls, str) and urls:
        return title, urls
    if isinstance(urls, list) and urls:
        for item in reversed(urls):
            if isinstance(item, dict):
                u = item.get("url") or item.get("link")
                if u:
                    return title, u
            elif isinstance(item, str) and item:
                return title, item

    return None, None


def _query_saavn_once(query: str):
    for base in SAAVN_API_BASES:
        endpoints = (
            (f"{base}/search/songs", {"query": query, "limit": 3}),
            (f"{base}/songs", {"query": query, "limit": 3}),
            (f"{base}/search", {"q": query}),
        )
        for endpoint, params in endpoints:
            try:
                resp = requests.get(
                    endpoint,
                    params=params,
                    headers={"User-Agent": DESKTOP_USER_AGENT},
                    timeout=10,
                )
                if resp.status_code != 200:
                    continue
                title, stream_url = _extract_from_saavn_payload(resp.json(), query)
                if stream_url:
                    return title, stream_url
            except Exception:
                continue
    return None, None


def fetch_jiosaavn_song(query: str):
    """Search JioSaavn across multiple endpoints with smart fallback queries."""
    candidates = [query.strip()]
    if query.strip().isdigit():
        candidates.extend([f"{query.strip()} song", f"{query.strip()} sidhu moose wala", f"{query.strip()} official"])
    elif len(query.strip()) <= 3:
        candidates.append(f"{query.strip()} song")

    for q in candidates:
        title, url = _query_saavn_once(q)
        if url:
            return title, url
    return None, None


def build_full_voice_note(stream_url: str, volume: int = 100):
    """Convert full song (any length) to voice-friendly .ogg via ffmpeg."""
    if not stream_url:
        return None

    tmp_dir = tempfile.mkdtemp(prefix="𝐕𝐄𝐄𝐑_vn_")
    ogg_path = os.path.join(tmp_dir, "full_song_voicenote.ogg")
    gain = max(0.0, min(2.5, volume / 100.0))

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        stream_url,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "48000",
        "-filter:a",
        f"volume={gain}",
        "-c:a",
        "libopus",
        "-b:a",
        "64k",
        ogg_path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=180,
            check=False,
        )
        if proc.returncode == 0 and os.path.exists(ogg_path) and os.path.getsize(ogg_path) > 1024:
            return ogg_path
    except Exception as exc:
        logger.error("Voice note conversion error: %s", exc)

    return None


def send_audio_file_to_gc(file_path: str) -> bool:
    """Attach and send audio/voice note file into active Instagram GC."""
    if not page or page.is_closed() or not file_path or not os.path.exists(file_path):
        return False

    try:
        page.bring_to_front()
        dismiss_popups(page)

        file_inputs = page.locator("input[type='file']")
        if file_inputs.count() == 0:
            for trigger_sel in (
                "div[aria-label*='Photo' i]",
                "div[aria-label*='Media' i]",
                "div[aria-label*='Add' i]",
                "svg[aria-label*='Photo' i]",
                "svg[aria-label*='Media' i]",
            ):
                try:
                    btn = page.locator(trigger_sel).last
                    if btn.is_visible(timeout=500):
                        btn.click(timeout=1000)
                        page.wait_for_timeout(400)
                        break
                except Exception:
                    continue

        file_inputs = page.locator("input[type='file']")
        if file_inputs.count() > 0:
            file_inputs.last.set_input_files(file_path, timeout=25000)
            page.wait_for_timeout(1200)

            for btn_sel in (
                "div[role='button']:has-text('Send')",
                "button:has-text('Send')",
                "div[aria-label='Send']",
                "button[aria-label='Send']",
            ):
                try:
                    btn = page.locator(btn_sel).last
                    if btn.is_visible(timeout=1000):
                        btn.click(timeout=1200)
                        page.wait_for_timeout(700)
                        break
                except Exception:
                    continue
            return True
    except Exception as exc:
        logger.warning("GC audio upload failed: %s", exc)

    return False


def get_thread_id() -> str:
    idx = active_thread_idx % len(GC_THREAD_IDS)
    return str(GC_THREAD_IDS[idx]).strip()


def close_call_page() -> None:
    global call_page, is_call_active
    is_call_active = False
    if call_page:
        try:
            if not call_page.is_closed():
                call_page.close()
        except Exception:
            pass
    call_page = None


def close_browser() -> None:
    global pw, context, page
    close_call_page()
    for obj, fn in ((page, "close"), (context, "close"), (pw, "stop")):
        if obj:
            try:
                getattr(obj, fn)()
            except Exception:
                pass
    pw = context = page = None


def dismiss_popups(target_page=None) -> None:
    p = target_page or page
    if not p or p.is_closed():
        return
    try:
        p.keyboard.press("Escape")
    except Exception:
        pass

    for label in (
        "Not Now",
        "Not now",
        "Allow all cookies",
        "Decline optional cookies",
        "Turn On",
        "Cancel",
        "Close",
        "Skip",
        "Dismiss",
    ):
        try:
            btn = p.locator(f"button:has-text('{label}'), div[role='button']:has-text('{label}')").first
            if btn.is_visible(timeout=350):
                btn.click(timeout=900)
                p.wait_for_timeout(150)
        except Exception:
            pass


def _is_error_page(target_page) -> bool:
    if not target_page or target_page.is_closed():
        return True
    try:
        u = (target_page.url or "").lower()
        return u.startswith("chrome-error://") or u.startswith("about:blank")
    except Exception:
        return True


def _has_report_problem_prompt(target_page) -> bool:
    if not target_page or target_page.is_closed():
        return False
    try:
        txt = (target_page.locator("body").inner_text() or "").lower()
        return any(
            phrase in txt
            for phrase in (
                "report a problem",
                "report problem",
                "something went wrong",
                "try again later",
            )
        )
    except Exception:
        return False


def _safe_goto(target_page, url: str, timeout_ms: int = 60000) -> bool:
    try:
        target_page.goto(url, wait_until="commit", timeout=timeout_ms)
        target_page.wait_for_timeout(2000)
        return not _is_error_page(target_page)
    except Exception as exc:
        logger.warning("Navigation warning for %s: %s", url, exc)
        return False


def _resolve_browser_binary() -> str:
    for candidate in (
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/brave-browser",
        "/usr/bin/brave-browser-stable",
    ):
        if shutil.which(candidate) or os.path.exists(candidate):
            return candidate
    return ""


def connect_and_open_gc(thread_id: str = None) -> None:
    """Launch persistent Chrome/Brave browser context and open target GC thread."""
    global pw, context, page
    if not SESSION_ID:
        raise ValueError("SESSION_ID is empty.")

    setup_virtual_audio_and_display()
    tid = (thread_id or get_thread_id()).strip()
    close_browser()

    os.makedirs(PERSISTENT_PROFILE_DIR, exist_ok=True)
    for lock_file in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lp = os.path.join(PERSISTENT_PROFILE_DIR, lock_file)
        if os.path.exists(lp):
            try:
                os.remove(lp)
            except Exception:
                pass

    browser_bin = _resolve_browser_binary()
    logger.info("Launching browser (%s) with persistent profile...", browser_bin or "playwright-chromium")

    pw = sync_playwright().start()
    launch_kwargs = {
        "user_data_dir": PERSISTENT_PROFILE_DIR,
        "headless": False,
        "ignore_default_args": ["--enable-automation"],
        "viewport": {"width": 1280, "height": 720},
        "user_agent": DESKTOP_USER_AGENT,
        "permissions": ["microphone", "camera"],
        "args": [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required",
        ],
    }
    if browser_bin:
        launch_kwargs["executable_path"] = browser_bin

    context = pw.chromium.launch_persistent_context(**launch_kwargs)
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
    )
    context.add_cookies(
        [
            {
                "name": "sessionid",
                "value": SESSION_ID,
                "domain": ".instagram.com",
                "path": "/",
                "httpOnly": True,
                "secure": True,
                "sameSite": "None",
            }
        ]
    )

    page = context.pages[0] if context.pages else context.new_page()
    _safe_goto(page, "https://www.instagram.com/", timeout_ms=60000)
    page.wait_for_timeout(1200)
    dismiss_popups(page)

    thread_url = f"https://www.instagram.com/direct/t/{tid}/"
    if not _safe_goto(page, thread_url, timeout_ms=60000):
        page.wait_for_timeout(1500)
        _safe_goto(page, thread_url, timeout_ms=60000)

    page.wait_for_timeout(2500)
    dismiss_popups(page)

    logger.info("Opened GC %s | Current URL: %s", tid, page.url)


def find_message_input():
    if not page or page.is_closed() or _is_error_page(page):
        return None
    selectors = [
        "div[contenteditable='true'][role='textbox']",
        "div[role='textbox'][contenteditable='true']",
        "div[contenteditable='true']",
        "textarea[placeholder*='Message']",
        "div[aria-label*='Message']",
        "textarea",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).last
            if loc.is_visible(timeout=900):
                return loc
        except Exception:
            continue
    return None


def _focus_input_safely(box) -> None:
    dismiss_popups(page)
    try:
        box.scroll_into_view_if_needed(timeout=1000)
    except Exception:
        pass
    try:
        box.click(timeout=1000)
        return
    except Exception:
        pass
    try:
        box.focus(timeout=1000)
        return
    except Exception:
        pass
    box.evaluate("el => { el.scrollIntoView({block: 'center'}); el.focus(); }")


def _try_send_once(text: str) -> bool:
    if _is_error_page(page):
        return False
    dismiss_popups(page)
    box = find_message_input()
    if not box:
        return False

    _focus_input_safely(box)
    page.wait_for_timeout(80)

    lines = text.split("\n")
    for idx, line in enumerate(lines):
        if line:
            page.keyboard.type(line, delay=3)
        if idx < len(lines) - 1:
            page.keyboard.down("Shift")
            page.keyboard.press("Enter")
            page.keyboard.up("Shift")

    page.wait_for_timeout(80)
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)

    for btn_sel in (
        "div[role='button']:has-text('Send')",
        "button:has-text('Send')",
        "div[aria-label='Send']",
        "button[aria-label='Send']",
    ):
        try:
            send_btn = page.locator(btn_sel).last
            if send_btn.is_visible(timeout=350):
                send_btn.click(timeout=900)
                page.wait_for_timeout(120)
                break
        except Exception:
            continue

    return True


def send_gc_message(text: str, bold_𝐕𝐄𝐄𝐑: bool = True) -> bool:
    global last_seen_event_key
    if not page or page.is_closed():
        return False

    final_text = to_𝐕𝐄𝐄𝐑_bold(text) if bold_𝐕𝐄𝐄𝐑 else text

    for attempt in range(1, 3):
        try:
            if _try_send_once(final_text):
                last_seen_event_key = f"__bot__:{final_text.strip()}"
                logger.info("Sent GC message: %s", final_text.replace("\n", " | "))
                return True
        except Exception as exc:
            logger.warning("Send attempt %s failed: %s", attempt, exc)

        if attempt == 1 and "/accounts/login" not in page.url:
            target = f"https://www.instagram.com/direct/t/{get_thread_id()}/" if _is_error_page(page) else page.url
            _safe_goto(page, target, timeout_ms=60000)
            page.wait_for_timeout(1800)

    return False


def get_latest_gc_message_with_sender():
    """Return (sender_username_or_empty, message_text, event_key) for latest GC message.

    Instagram's message DOM changes frequently. Search progressively wider message
    containers and prefer a username that is already in the configured allowlist.
    """
    if not page or page.is_closed() or _is_error_page(page):
        return None, None, None
    try:
        info = page.evaluate(
            """(allowedUsers) => {
                const allowed = new Set((allowedUsers || []).map(x => String(x).toLowerCase()));
                const ignored = new Set([
                    "direct", "explore", "accounts", "reels", "stories", "p", "about",
                    "privacy", "terms", "directory", "emails", "challenge"
                ]);
                const nodes = Array.from(document.querySelectorAll("div[dir='auto']"));

                for (let i = nodes.length - 1; i >= Math.max(0, nodes.length - 20); i--) {
                    const el = nodes[i];
                    const txt = (el.innerText || "").trim();
                    if (!txt) continue;

                    let sender = "";
                    let ancestor = el;
                    // Walk outward: the closest message container is the most reliable.
                    for (let depth = 0; depth < 12 && ancestor; depth++) {
                        const links = Array.from(ancestor.querySelectorAll("a[href]"));
                        const usernames = [];
                        for (const a of links) {
                            try {
                                const path = new URL(a.href, location.origin).pathname
                                    .replace(/^\/+|\/+$/g, "");
                                if (!path || path.includes("/")) continue;
                                const candidate = decodeURIComponent(path).replace(/^@/, "").toLowerCase();
                                if (!ignored.has(candidate) && /^[a-z0-9._]{1,30}$/.test(candidate)) {
                                    usernames.push(candidate);
                                }
                            } catch (e) {}
                        }
                        if (usernames.length) {
                            sender = usernames.find(u => allowed.has(u)) || usernames[0];
                            break;
                        }

                        const aria = (ancestor.getAttribute("aria-label") || "").trim();
                        const match = aria.match(/(?:from|by|sent by)\s+@?([a-zA-Z0-9._]+)/i);
                        if (match) {
                            sender = match[1].toLowerCase();
                            break;
                        }
                        ancestor = ancestor.parentElement;
                    }

                    const key = `${sender || "unknown"}::${txt}::${nodes.length}`;
                    return { sender, txt, key };
                }
                return null;
            }""",
            sorted(ALLOWED_USERNAMES),
        )
        if not info or not info.get("txt"):
            return None, None, None
        sender = (info.get("sender") or "").strip().lstrip("@").lower()
        return sender, info["txt"].strip(), info["key"]
    except Exception as exc:
        logger.debug("Could not extract latest GC sender/message: %s", exc)
        return None, None, None


def _is_strictly_allowed_sender(sender: str) -> bool:
    """Strictly allow ONLY usernames explicitly listed in ALLOWED_USERNAMES."""
    clean = (sender or "").strip().strip("/ \t\r\n").lstrip("@").lower()
    if not clean or not ALLOWED_USERNAMES:
        return False
    return clean in ALLOWED_USERNAMES


def _inject_call_keepalive(target_page) -> None:
    if not target_page or target_page.is_closed():
        return
    try:
        target_page.evaluate(
            """() => {
                if (!window.__𝐕𝐄𝐄𝐑KeepAliveInterval) {
                    window.__𝐕𝐄𝐄𝐑KeepAliveInterval = setInterval(() => {
                        try {
                            const AudioCtx = window.AudioContext || window.webkitAudioContext;
                            if (AudioCtx && !window.__𝐕𝐄𝐄𝐑AudioCtx) {
                                window.__𝐕𝐄𝐄𝐑AudioCtx = new AudioCtx();
                            }
                            if (window.__𝐕𝐄𝐄𝐑AudioCtx && window.__𝐕𝐄𝐄𝐑AudioCtx.state === 'suspended') {
                                window.__𝐕𝐄𝐄𝐑AudioCtx.resume();
                            }
                        } catch (e) {}
                    }, 3000);
                }
            }"""
        )
    except Exception:
        pass


def _click_any_call_button(target_page, mode: str = "start") -> bool:
    """Try multiple button selectors for starting or joining a call."""
    if mode == "join":
        selectors = (
            "xpath=//span[contains(translate(text(), 'JOIN', 'join'), 'join')]/ancestor::div[@role='button']",
            "div[role='button']:has-text('Join call')",
            "div[role='button']:has-text('Join')",
            "button:has-text('Join call')",
            "button:has-text('Join')",
            "div[role='button'][aria-label*='Join' i]",
            "button[aria-label*='Join' i]",
            "div[role='button'][aria-label*='Answer' i]",
            "button[aria-label*='Answer' i]",
            "div[role='button'][aria-label*='Accept' i]",
            "button[aria-label*='Accept' i]",
        )
    else:
        selectors = (
            "xpath=//span[text()='Start call']/ancestor::div[@role='button']",
            "xpath=//span[contains(translate(text(), 'START CALL', 'start call'), 'start call')]/ancestor::div[@role='button']",
            "xpath=//span[text()='Join call']/ancestor::div[@role='button']",
            "div[role='button']:has-text('Start call')",
            "div[role='button']:has-text('Join call')",
            "button:has-text('Start call')",
            "button:has-text('Join call')",
            "div[role='button'][aria-label*='Start call' i]",
            "button[aria-label*='Start call' i]",
            "div[role='button'][aria-label*='Call' i]",
            "button[aria-label*='Call' i]",
        )

    for _ in range(4):
        for sel in selectors:
            try:
                btn = target_page.locator(sel).first
                if btn.is_visible(timeout=1200):
                    btn.click(timeout=2000)
                    logger.info("Clicked call button (%s) via %s", mode, sel)
                    return True
            except Exception:
                continue
        target_page.wait_for_timeout(1000)
    return False


def start_gc_call() -> str:
    """Start call in dedicated call tab and wait for server_info_data= redirect."""
    global call_page, is_call_active
    if not page or page.is_closed() or _is_error_page(page):
        is_call_active = False
        return "⚠️ 𝐕𝐄𝐄𝐑 GC PAGE NOT LOADED."

    match = re.search(r"/direct/t/(\d+)", page.url)
    tid = match.group(1) if match else get_thread_id()

    if call_page and not call_page.is_closed() and "server_info_data=" in (call_page.url or ""):
        is_call_active = True
        return f"📞✨ 𝐕𝐄𝐄𝐑 CALL ALREADY LIVE ✨📞\n🧵 GC: {tid}"

    close_call_page()
    call_page = context.new_page()

    call_url = f"https://www.instagram.com/call/?has_video=false&ig_thread_id={tid}"
    if not _safe_goto(call_page, call_url, timeout_ms=60000):
        close_call_page()
        is_call_active = False
        return "⚠️ 𝐕𝐄𝐄𝐑 CALL PAGE NAVIGATION FAILED."

    call_page.wait_for_timeout(2000)
    dismiss_popups(call_page)

    if _has_report_problem_prompt(call_page):
        close_call_page()
        is_call_active = False
        return "⚠️ INSTAGRAM SHOWED 'REPORT A PROBLEM' ON CALL TAB. USE /vn <song> OR TRY AGAIN."

    if not _click_any_call_button(call_page, mode="start"):
        close_call_page()
        is_call_active = False
        return "⚠️ START CALL BUTTON NOT FOUND ON CALL SCREEN."

    redirected = False
    for _ in range(30):
        call_page.wait_for_timeout(500)
        if _has_report_problem_prompt(call_page):
            close_call_page()
            is_call_active = False
            return "⚠️ INSTAGRAM SHOWED 'REPORT A PROBLEM' AFTER START CALL."
        if "server_info_data=" in (call_page.url or ""):
            redirected = True
            logger.info("Call redirected with server_info_data: %s", call_page.url)
            break

    _inject_call_keepalive(call_page)
    is_call_active = True

    try:
        page.bring_to_front()
    except Exception:
        pass

    if redirected:
        return (
            f"📞🔥 𝐕𝐄𝐄𝐑 CALL LOCKED & LIVE 🔥📞\n"
            f"🧵 GC: {tid}\n"
            f"🎵 USE /song <name> TO PLAY IN CALL\n"
            f"🛑 USE /endcall TO HANG UP"
        )
    return (
        f"📞⚡ 𝐕𝐄𝐄𝐑 CALL STARTED (STAYING ON) ⚡📞\n"
        f"🧵 GC: {tid}\n"
        f"🎵 USE /song <name> TO PLAY IN CALL"
    )


def join_existing_gc_call() -> str:
    """Join an already running GC call immediately (/callup or /call up)."""
    global call_page, is_call_active
    if not page or page.is_closed() or _is_error_page(page):
        is_call_active = False
        return "⚠️ 𝐕𝐄𝐄𝐑 GC PAGE NOT LOADED."

    match = re.search(r"/direct/t/(\d+)", page.url)
    tid = match.group(1) if match else get_thread_id()

    page.bring_to_front()
    dismiss_popups(page)

    if _click_any_call_button(page, mode="join"):
        page.wait_for_timeout(1200)
        if _has_report_problem_prompt(page):
            is_call_active = False
            return "⚠️ INSTAGRAM SHOWED 'REPORT A PROBLEM' ON /callup. TRY /vn <SONG>."
        is_call_active = True
        return (
            f"📞⚡ 𝐕𝐄𝐄𝐑 JOINED LIVE GC CALL ⚡📞\n"
            f"🧵 GC: {tid}\n"
            f"🎵 USE /song <name> TO PLAY IN CALL"
        )

    close_call_page()
    call_page = context.new_page()
    call_url = f"https://www.instagram.com/call/?has_video=false&ig_thread_id={tid}"
    if not _safe_goto(call_page, call_url, timeout_ms=60000):
        close_call_page()
        is_call_active = False
        return "⚠️ 𝐕𝐄𝐄𝐑 CALLUP NAVIGATION FAILED."

    call_page.wait_for_timeout(2000)
    dismiss_popups(call_page)

    if _has_report_problem_prompt(call_page):
        close_call_page()
        is_call_active = False
        return "⚠️ INSTAGRAM SHOWED 'REPORT A PROBLEM' ON CALL TAB. USE /vn <SONG>."

    if not (_click_any_call_button(call_page, mode="join") or _click_any_call_button(call_page, mode="start")):
        close_call_page()
        is_call_active = False
        return "⚠️ NO ACTIVE OR JOINABLE CALL BUTTON FOUND."

    for _ in range(24):
        call_page.wait_for_timeout(500)
        if _has_report_problem_prompt(call_page):
            close_call_page()
            is_call_active = False
            return "⚠️ INSTAGRAM SHOWED 'REPORT A PROBLEM' DURING /callup."
        if "server_info_data=" in (call_page.url or ""):
            break

    _inject_call_keepalive(call_page)
    is_call_active = True
    try:
        page.bring_to_front()
    except Exception:
        pass

    return (
        f"📞🔥 𝐕𝐄𝐄𝐑 CALLUP CONNECTED 🔥📞\n"
        f"🧵 GC: {tid}\n"
        f"🎵 USE /song <name> TO PLAY IN CALL"
    )


def end_gc_call() -> str:
    """Hang up active call and close call tab when owner requests."""
    global call_page, is_call_active
    tid = get_thread_id()

    for target in (call_page, page):
        if target and not target.is_closed() and not _is_error_page(target):
            for sel in (
                "div[role='button'][aria-label='End call']",
                "div[role='button'][aria-label='Leave call']",
                "button[aria-label*='End call']",
                "button[aria-label*='Leave call']",
                "div[role='button']:has-text('End call')",
                "div[role='button']:has-text('Leave call')",
            ):
                try:
                    btn = target.locator(sel).last
                    if btn.is_visible(timeout=700):
                        btn.click(timeout=1200)
                        target.wait_for_timeout(300)
                        break
                except Exception:
                    continue

    close_call_page()
    is_call_active = False
    try:
        if page and not page.is_closed() and not _is_error_page(page):
            page.bring_to_front()
    except Exception:
        pass
    return f"📴✨ 𝐕𝐄𝐄𝐑 CALL ENDED ✨📴\n🧵 GC: {tid}"


def keep_call_alive() -> None:
    """Keep WebRTC AudioContext alive in call tab without interfering with GC chat."""
    global is_call_active
    if not is_call_active:
        return
    if call_page and not call_page.is_closed():
        try:
            _inject_call_keepalive(call_page)
            body_txt = (call_page.locator("body").inner_text() or "").lower()
            if "call ended" in body_txt:
                logger.warning("Call ended remotely.")
                is_call_active = False
        except Exception:
            pass
    else:
        is_call_active = False


def generate_𝐕𝐄𝐄𝐑_ai_reply(thread_id: str, user_message: str) -> str:
    """Generate polite, guideline-safe AI reply with multi-key OpenAI rotation."""
    global current_key_idx

    if ABUSE_PATTERNS.search(user_message):
        return (
            "⚠️ 𝐕𝐄𝐄𝐑 NOT ALLOWED TO USE ABUSIVE OR DISRESPECTFUL LANGUAGE!\n"
            "🛡️ PLEASE FOLLOW 𝐕𝐄𝐄𝐑 COMMUNITY GUIDELINES."
        )

    history = chat_history_by_thread.setdefault(thread_id, [])
    history.append({"role": "user", "content": user_message})
    if len(history) > 10:
        history[:] = history[-10:]

    system_prompt = (
        f"You are 𝐕𝐄𝐄𝐑 AI Assistant inside an Instagram Group Chat created by developer @{OWNER_USERNAME}. "
        "Reply in clean, friendly, respectful Hinglish or English matching the user's vibe, "
        "keeping responses concise (1 to 3 short sentences max). "
        "Strictly follow 𝐕𝐄𝐄𝐑 Guidelines: never use abusive language, hate speech, adult/NSFW content, "
        "harassment, or unsafe instructions. If someone asks you to abuse or violate rules, refuse strictly "
        "by saying: '𝐕𝐄𝐄𝐑 NOT ALLOWED TO VIOLATE 𝐕𝐄𝐄𝐑 GUIDELINES.'"
    )

    messages = [{"role": "system", "content": system_prompt}] + history
    total_keys = len(OPENAI_API_KEYS)

    for offset in range(total_keys):
        idx = (current_key_idx + offset) % total_keys
        api_key = OPENAI_API_KEYS[idx]

        if time.time() < key_cooldown_map.get(idx, 0):
            continue

        try:
            client = OpenAI(api_key=api_key, timeout=15.0)
            resp = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=messages,
                max_tokens=130,
                temperature=0.7,
            )
            reply = (resp.choices[0].message.content or "").strip()
            if reply:
                current_key_idx = idx
                history.append({"role": "assistant", "content": reply})
                return reply
        except Exception as exc:
            logger.warning("OpenAI Key #%s failed/limited: %s", idx + 1, exc)
            key_cooldown_map[idx] = time.time() + 60
            continue

    return "⏳ 𝐕𝐄𝐄𝐑 AI KEYS ARE CURRENTLY BUSY OR RATE-LIMITED. TRY AGAIN IN A MINUTE."


def _deliver_song(query: str, loop_mode: bool = False, stream_call: bool = True, send_vn: bool = False) -> None:
    global current_song, current_stream_url

    send_gc_message(f"🔎🎶 𝐕𝐄𝐄𝐑 SEARCHING: {query}")
    title, url = fetch_jiosaavn_song(query)
    if not url:
        send_gc_message("❌ TRACK NOT FOUND ON JIOSAAVN.")
        return

    current_song = title
    current_stream_url = url

    if stream_call:
        play_stream_in_call(url, current_volume, loop=loop_mode)
        call_note = "CALL LIVE" if is_call_active else "CALL BLOCKED - USE /vn <SONG>"
        send_gc_message(
            f"🎶🔥 𝐕𝐄𝐄𝐑 AUDIO STREAM STARTED 🔥🎶\n"
            f"🎧 {title}\n"
            f"🔊 VOL: {current_volume}% | 🔁 LOOP: {'ON' if loop_mode else 'OFF'}\n"
            f"📞 {call_note}"
        )

    if send_vn:
        send_gc_message(f"🎙️⏳ 𝐕𝐄𝐄𝐑 PREPARING FULL VOICE NOTE: {title}...")
        vn_path = build_full_voice_note(url, volume=current_volume)
        if vn_path and send_audio_file_to_gc(vn_path):
            send_gc_message(f"🎙️✅ 𝐕𝐄𝐄𝐑 FULL VOICE NOTE SENT: {title}")
        else:
            send_gc_message(f"🎧 𝐕𝐄𝐄𝐑 TRACK LINK: {title}\n🔗 {url}")


def _is_ai_triggered(raw_text: str) -> bool:
    tid = get_thread_id()
    if tid not in ai_enabled_threads:
        return False
    low = raw_text.lower()
    if f"@{BOT_MENTION_TAG}" in low or "𝐕𝐄𝐄𝐑" in low or raw_text.startswith("?"):
        return True
    return False


def handle_command(raw_text: str) -> None:
    global active_thread_idx

    text = raw_text.strip()
    if not (text.startswith("/") or text.startswith("!")):
        return

    parts = text.split()
    cmd = parts[0][1:].lower()

    if cmd in ("help", "cmds"):
        send_gc_message(
            "⚡✨ 𝐕𝐄𝐄𝐑 CONTROL PANEL ✨⚡\n"
            "• /call — START GC CALL (LOCKED)\n"
            "• /callup — JOIN EXISTING GC CALL\n"
            "• /endcall — END ACTIVE GC CALL\n"
            "• /song <name> • /loop <name> • /vn <name>\n"
            "• /pause • /resume — PAUSE / RESUME AT SAME SPOT\n"
            "• /up • /down • /vol <0-250> • /mute • /max\n"
            "• /stop • /status • /ping • /aion • /aioff"
        )

    elif cmd == "ping":
        send_gc_message(
            f"⚡🔥 𝐕𝐄𝐄𝐑 PONG! BOT ONLINE 🔥⚡\n"
            f"👑 DEV: @{OWNER_USERNAME}\n"
            f"🔊 VOL: {current_volume}% | 📞 CALL: {'LIVE' if is_call_active else 'OFF'} | 🤖 AI: {'ON' if get_thread_id() in ai_enabled_threads else 'OFF'}"
        )

    elif cmd == "status":
        state_str = "PAUSED" if is_paused else ("PLAYING" if (mpv_proc and mpv_proc.poll() is None) else "STOPPED")
        send_gc_message(
            f"📊✨ 𝐕𝐄𝐄𝐑 LIVE STATUS ✨📊\n"
            f"🎵 TRACK: {current_song or 'NONE'} ({state_str})\n"
            f"🔊 VOL: {current_volume}% | 🔁 LOOP: {'ON' if is_looping else 'OFF'}\n"
            f"📞 CALL: {'LIVE' if is_call_active else 'OFF'} | 🤖 AI: {'ON' if get_thread_id() in ai_enabled_threads else 'OFF'}"
        )

    elif cmd == "aion":
        tid = get_thread_id()
        ai_enabled_threads.add(tid)
        send_gc_message(
            f"🤖✅ 𝐕𝐄𝐄𝐑 AI CHAT ENABLED IN THIS GC!\n"
            f"💬 TAG @{BOT_MENTION_TAG.upper()} OR WRITE '𝐕𝐄𝐄𝐑' TO CHAT."
        )

    elif cmd == "aioff":
        tid = get_thread_id()
        ai_enabled_threads.discard(tid)
        send_gc_message("🤖🛑 𝐕𝐄𝐄𝐑 AI CHAT DISABLED IN THIS GC.")

    elif cmd == "callup" or (cmd == "call" and len(parts) > 1 and parts[1].lower() == "up"):
        send_gc_message("📞⚡ 𝐕𝐄𝐄𝐑 CALLUP — JOINING ACTIVE CALL... ⚡📞")
        try:
            res = join_existing_gc_call()
            send_gc_message(res)
        except Exception as exc:
            logger.error("Callup error: %s", exc)
            send_gc_message(f"⚠️ CALLUP ERROR: {exc}")

    elif cmd == "call":
        send_gc_message("📞⏳ 𝐕𝐄𝐄𝐑 STARTING GC CALL... ⏳📞")
        try:
            res = start_gc_call()
            send_gc_message(res)
        except Exception as exc:
            logger.error("Call error: %s", exc)
            send_gc_message(f"⚠️ CALL ERROR: {exc}")

    elif cmd in ("endcall", "hangup", "leavecall"):
        res = end_gc_call()
        send_gc_message(res)

    elif cmd in ("song", "play", "loop"):
        if len(parts) < 2:
            send_gc_message(f"⚠️ USAGE: /{cmd} <song name>")
            return
        query = " ".join(parts[1:])
        _deliver_song(query, loop_mode=(cmd == "loop"), stream_call=True, send_vn=False)

    elif cmd in ("vn", "voicenote"):
        if len(parts) < 2:
            send_gc_message(f"⚠️ USAGE: /{cmd} <song name>")
            return
        query = " ".join(parts[1:])
        _deliver_song(query, loop_mode=False, stream_call=False, send_vn=True)

    elif cmd == "pause":
        if pause_audio():
            send_gc_message(f"⏸️✨ 𝐕𝐄𝐄𝐑 PAUSED AT CURRENT SPOT ({current_song or 'AUDIO'})")
        else:
            send_gc_message("⚠️ NO ACTIVE SONG PLAYING TO PAUSE.")

    elif cmd in ("resume", "unpause"):
        if resume_audio():
            send_gc_message(f"▶️🔥 𝐕𝐄𝐄𝐑 RESUMED FROM SAME SPOT ({current_song or 'AUDIO'})")
        else:
            send_gc_message("⚠️ NO PAUSED SONG TO RESUME.")

    elif cmd == "up":
        step = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
        send_gc_message(f"🔊⬆️ 𝐕𝐄𝐄𝐑 VOLUME UP ➔ {set_volume(current_volume + step)}%")

    elif cmd == "down":
        step = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
        send_gc_message(f"🔉⬇️ 𝐕𝐄𝐄𝐑 VOLUME DOWN ➔ {set_volume(current_volume - step)}%")

    elif cmd == "vol":
        if len(parts) < 2 or not parts[1].isdigit():
            send_gc_message(f"🔊 CURRENT: {current_volume}% | USAGE: /vol <0-250>")
            return
        send_gc_message(f"🔊⚡ 𝐕𝐄𝐄𝐑 VOLUME SET ➔ {set_volume(int(parts[1]))}%")

    elif cmd == "mute":
        send_gc_message(f"🔇 𝐕𝐄𝐄𝐑 MUTED ➔ {set_volume(0)}%")

    elif cmd == "max":
        send_gc_message(f"🔥🔊 𝐕𝐄𝐄𝐑 MAX VOLUME ➔ {set_volume(250)}%")

    elif cmd == "stop":
        stop_audio()
        send_gc_message("⏹️✨ 𝐕𝐄𝐄𝐑 AUDIO STOPPED ✨⏹️")

    elif cmd == "nextgc":
        active_thread_idx = (active_thread_idx + 1) % len(GC_THREAD_IDS)
        tid = get_thread_id()
        connect_and_open_gc(tid)
        send_gc_message(f"🚀⚡ 𝐕𝐄𝐄𝐑 BOT CONNECTED 🔥🚀\n🧵 GC: {tid}")

    elif cmd == "gc":
        if len(parts) < 2 or not parts[1].isdigit():
            send_gc_message("⚠️ USAGE: /gc <thread_id>")
            return
        tid = parts[1].strip()
        connect_and_open_gc(tid)
        send_gc_message(f"🚀⚡ 𝐕𝐄𝐄𝐑 BOT CONNECTED 🔥🚀\n🧵 GC: {tid}")


def main() -> None:
    global last_seen_event_key

    logger.info("𝐕𝐄𝐄𝐑 Bot starting... ALLOWED USERS LOCKED: %s", sorted(ALLOWED_USERNAMES))
    setup_virtual_audio_and_display()
    connect_and_open_gc(get_thread_id())

    tid = get_thread_id()
    logger.info("BOT STARTED SUCCESSFULLY | Dev: @%s | GC: %s", OWNER_USERNAME, tid)
    send_gc_message(f"🚀⚡ 𝐕𝐄𝐄𝐑 BOT STARTED SUCCESSFULLY 🔥🚀\n🧵 GC: {tid} | 👑 @{OWNER_USERNAME}")

    time.sleep(0.5)
    _, _, last_seen_event_key = get_latest_gc_message_with_sender()

    while True:
        try:
            if not page or page.is_closed():
                logger.warning("Chromium page closed; reconnecting...")
                connect_and_open_gc(get_thread_id())
                _, _, last_seen_event_key = get_latest_gc_message_with_sender()

            keep_call_alive()

            sender, latest, event_key = get_latest_gc_message_with_sender()
            if latest and event_key and event_key != last_seen_event_key:
                last_seen_event_key = event_key
                if not _is_strictly_allowed_sender(sender):
                    logger.info(
                        "UNAUTHORIZED OR UNKNOWN SENDER IGNORED | sender=%s | text=%s",
                        sender or "EMPTY",
                        latest[:60],
                    )
                    continue
                if latest.startswith("/") or latest.startswith("!"):
                    handle_command(latest)
                elif _is_ai_triggered(latest):
                    reply = generate_𝐕𝐄𝐄𝐑_ai_reply(get_thread_id(), latest)
                    send_gc_message(f"🤖💬 {reply}")
        except Exception as exc:
            logger.error("Main loop error: %s", exc)
            try:
                connect_and_open_gc(get_thread_id())
            except Exception as re_exc:
                logger.error("Reconnect failed: %s", re_exc)

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
