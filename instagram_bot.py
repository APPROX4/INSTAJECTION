"""
INSTAJECTION — Instagram Selenium Automation Engine.
Handles browser setup, login, profile scrolling, post collection,
carousel image extraction, reel video capture, and anti-ban measures.
"""

import os
import sys
import re
import time
from pathlib import Path
import base64
import random
import threading
from types import SimpleNamespace
from typing import List, Dict, Optional, Tuple, Set
from urllib.parse import urlparse, urlsplit, urlunsplit, parse_qsl

import requests as http_requests  # renamed to avoid selenium conflict

from selenium import webdriver
from selenium.webdriver.firefox.service import Service as FxService
from selenium.webdriver.firefox.options import Options as FxOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
    WebDriverException,
)

try:
    from webdriver_manager.firefox import GeckoDriverManager
    from webdriver_manager.core.download_manager import WDMDownloadManager
    from webdriver_manager.core.file_manager import File as WDMFile
except ImportError:
    GeckoDriverManager = None
    WDMDownloadManager = None
    WDMFile = None

from downloader import DownloadManager


if WDMDownloadManager is not None:
    class _ProgressWDMDownloadManager(WDMDownloadManager):
        """Stream geckodriver archive with live percentage and MB progress callbacks."""

        def __init__(self, log_cb, progress_cb=None, stop_check=None):
            super().__init__()
            self._log = log_cb
            self._progress = progress_cb
            self._stop_check = stop_check
            self.downloaded = False

        def download_file(self, url: str) -> WDMFile:
            self.downloaded = True
            response = self._http_client.get(url)
            file_name = self.extract_filename_from_url(url)
            total = int(response.headers.get("content-length") or 0)
            buf = bytearray()
            last_emit = 0.0
            last_pct = -1

            if total > 0:
                mb_total = total / (1024 * 1024)
                self._log(f"Downloading geckodriver: 0% (0.0 / {mb_total:.1f} MB)")
                if self._progress:
                    self._progress("DRIVER", 0.0, None)
            else:
                self._log("Downloading geckodriver…")

            for chunk in response.iter_content(chunk_size=16384):
                if self._stop_check and self._stop_check():
                    raise InterruptedError("Driver download stopped by user.")
                if not chunk:
                    continue
                buf.extend(chunk)
                now = time.time()
                if total > 0:
                    pct = min(100, int(len(buf) * 100 / total))
                    if pct >= last_pct + 5 or (now - last_emit) >= 0.25 or pct == 100:
                        last_pct = pct
                        last_emit = now
                        mb_done = len(buf) / (1024 * 1024)
                        mb_total = total / (1024 * 1024)
                        self._log(
                            f"Downloading geckodriver: {pct}% ({mb_done:.1f} / {mb_total:.1f} MB)"
                        )
                        if self._progress:
                            self._progress("DRIVER", pct / 100.0, None)
                elif (now - last_emit) >= 0.35:
                    last_emit = now
                    mb_done = len(buf) / (1024 * 1024)
                    self._log(f"Downloading geckodriver: {mb_done:.1f} MB")

            stream_obj = SimpleNamespace(
                content=bytes(buf),
                headers=getattr(response, "headers", {}),
            )
            self._log("Extracting geckodriver archive…")
            return WDMFile(stream_obj, file_name)
else:
    _ProgressWDMDownloadManager = None


# ═══════════════════════════════════════════════════════════════
#  InstagramBot
# ═══════════════════════════════════════════════════════════════

class InstagramBot:
    """Selenium-based Instagram scraper with anti-ban intelligence."""

    LOGIN_URL = "https://www.instagram.com/accounts/login/"
    BASE_URL = "https://www.instagram.com"

    # ── Anti-ban timing (seconds) ──────────────────────────────
    ACT_MIN, ACT_MAX = 2.0, 5.0          # general action pause
    SCROLL_MIN, SCROLL_MAX = 3.0, 7.0    # between scrolls
    TYPE_MIN, TYPE_MAX = 0.05, 0.15      # per-character typing
    MAX_SCROLL_STALLS = 8                 # scroll-end detection

    # ── Constructor ────────────────────────────────────────────

    def __init__(self, log_callback=None, stop_flag=None, progress_callback=None):
        self.driver = None
        self._driver_lock = threading.Lock()
        self.log = log_callback or print
        self.stop_flag = stop_flag        # threading.Event
        self.progress_callback = progress_callback
        self.action_count = 0
        self.post_count = 0
        self.image_posts: List[Dict] = []
        self.reel_posts: List[Dict] = []
        self.highlights: List[Dict] = []
        self.download_manager: Optional[DownloadManager] = None
        self._current_phase = "READY"
        self._current_fraction: Optional[float] = None

    def _report_progress(
        self,
        phase: str,
        fraction: Optional[float] = None,
        stats: Optional[Dict[str, int]] = None,
    ):
        self._current_phase = phase
        self._current_fraction = fraction
        if self.progress_callback:
            try:
                self.progress_callback(phase, fraction, stats)
            except Exception:
                pass

    @staticmethod
    def _dm_stats(dm: Optional[DownloadManager]) -> Optional[Dict[str, int]]:
        if not dm:
            return None
        return {
            "images": dm.total_images + dm.skipped_images,
            "reels": dm.total_reels + dm.skipped_reels,
            "highlights": dm.total_highlights + dm.skipped_highlights,
        }

    # ── Flow control helpers ───────────────────────────────────

    def should_stop(self) -> bool:
        return bool(self.stop_flag and self.stop_flag.is_set())

    def _sleep(self, lo: float = None, hi: float = None):
        """Interruptible random-range sleep (wakes instantly on stop_flag)."""
        lo = lo or self.ACT_MIN
        hi = hi or self.ACT_MAX
        duration = random.uniform(lo, hi)
        if self.should_stop():
            return
        if self.stop_flag is not None and hasattr(self.stop_flag, "wait"):
            self.stop_flag.wait(timeout=duration)
            return
        end = time.time() + duration
        while time.time() < end:
            if self.should_stop():
                return
            time.sleep(min(0.25, end - time.time()))

    def _human_type(self, element, text: str):
        """Character-by-character typing with random delays."""
        for ch in text:
            if self.should_stop():
                return
            element.send_keys(ch)
            time.sleep(random.uniform(self.TYPE_MIN, self.TYPE_MAX))

    def _fast_fill(self, element, text: str):
        """Instant fill (copy-paste mode) for credentials."""
        element.clear()
        element.send_keys(text)

    def _rate_check(self):
        """No-op — all breaks removed per user request."""
        self.action_count += 1

    # ═══════════════════════════════════════════════════════════
    #  BROWSER SETUP
    # ═══════════════════════════════════════════════════════════

    @staticmethod
    def _portable_roots() -> list:
        roots = []
        is_packaged_exe = getattr(sys, "frozen", False) or (
            Path(sys.executable).name.lower().startswith("instajection")
        )
        if is_packaged_exe:
            roots.append(Path(sys.executable).resolve().parent)
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                roots.append(Path(meipass))
        roots.append(Path(__file__).resolve().parent)
        return roots

    def _find_local_geckodriver(self) -> Optional[str]:
        """Locate a portable geckodriver binary beside the EXE or script."""
        exe_name = "geckodriver.exe" if sys.platform == "win32" else "geckodriver"
        for root in self._portable_roots():
            candidate = root / exe_name
            if candidate.is_file():
                return str(candidate)
        return None

    def _find_local_firefox(self) -> Optional[str]:
        """Locate a portable Firefox browser folder beside the EXE if present."""
        if sys.platform != "win32":
            return None
        for root in self._portable_roots():
            for rel in ("firefox\\firefox.exe", "Firefox\\firefox.exe", "FirefoxPortable\\App\\Firefox64\\firefox.exe"):
                candidate = root / rel
                if candidate.is_file():
                    return str(candidate)
        return None

    def setup_browser(self) -> bool:
        """Launch Firefox with stealth/anti-detect options."""
        try:
            self._report_progress("BROWSER", None)
            self.log("🔧 Configuring Firefox WebDriver…")
            opts = FxOptions()
            local_fx = self._find_local_firefox()
            if local_fx:
                opts.binary_location = local_fx
                self.log("Using local portable Firefox binary")

            # ── 720p window ────────────────────────────────────
            opts.add_argument("--width=1280")
            opts.add_argument("--height=720")

            # ── Disable notifications ──────────────────────────
            opts.set_preference("dom.webnotifications.enabled", False)
            opts.set_preference("dom.push.enabled", False)

            # ── Disable password manager / autofill ────────────
            opts.set_preference("signon.rememberSignons", False)
            opts.set_preference("signon.autofillForms", False)
            opts.set_preference("signon.formlessCapture.enabled", False)

            # ── Disable translation ────────────────────────────
            opts.set_preference("browser.translations.automaticallyPopup", False)
            opts.set_preference("browser.translations.enable", False)

            # ── Anti-detection ─────────────────────────────────
            opts.set_preference("dom.webdriver.enabled", False)
            opts.set_preference("useAutomationExtension", False)
            opts.set_preference(
                "general.useragent.override",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
                "Gecko/20100101 Firefox/128.0",
            )

            # ── Disable geolocation / media popups ─────────────
            opts.set_preference("geo.enabled", False)
            opts.set_preference("media.autoplay.default", 5)

            # ── Enable performance logging for network capture ─
            opts.set_preference("devtools.netmonitor.enabled", True)

            # ── Resolve geckodriver ────────────────────────────
            try:
                local_driver = self._find_local_geckodriver()
                if local_driver:
                    self.log("Geckodriver ready (local portable)")
                    svc = FxService(local_driver)
                elif GeckoDriverManager is not None:
                    self.log("📥 Checking geckodriver cache & version…")
                    if _ProgressWDMDownloadManager is not None:
                        wdm_dl = _ProgressWDMDownloadManager(
                            self.log, self._report_progress, self.should_stop
                        )
                        driver_path = GeckoDriverManager(download_manager=wdm_dl).install()
                        if not wdm_dl.downloaded:
                            self.log("Geckodriver ready (cached)")
                    else:
                        driver_path = GeckoDriverManager().install()
                    svc = FxService(driver_path)
                else:
                    svc = FxService()
            except InterruptedError:
                return False
            except Exception as exc:
                self.log(f"⚠️  webdriver-manager issue: {exc}")
                self.log("🔄 Falling back to system geckodriver…")
                svc = FxService()

            self._report_progress("BROWSER", None)
            self.log("🚀 Launching Firefox browser…")
            drv = webdriver.Firefox(service=svc, options=opts)
            if self.should_stop():
                try:
                    drv.quit()
                except Exception:
                    pass
                return False
            with self._driver_lock:
                self.driver = drv
            self.driver.set_window_size(1280, 720)
            self.driver.set_page_load_timeout(45)
            self.driver.implicitly_wait(0)

            self.log("Firefox WebDriver ready (1280x720)")
            return True

        except WebDriverException as exc:
            if self.should_stop():
                return False
            self.log(f"❌ WebDriver error: {str(exc)[:250]}")
            self.log("💡 Make sure Firefox is installed on this machine.")
            return False
        except Exception as exc:
            if self.should_stop():
                return False
            self.log(f"❌ Browser setup failed: {str(exc)[:250]}")
            return False

    # ═══════════════════════════════════════════════════════════
    #  LOGIN
    # ═══════════════════════════════════════════════════════════

    def login(self, username: str, password: str) -> Tuple[bool, str]:
        """Log in to Instagram and handle popups / error states."""
        try:
            self._report_progress("LOGIN", None)
            self.log("🌐 Opening Instagram login page…")
            self.driver.get(self.LOGIN_URL)
            self._sleep(3, 6)
            if self.should_stop():
                return False, "Stopped by user."

            # ── Cookie consent ─────────────────────────────────
            self._accept_cookies()
            if self.should_stop():
                return False, "Stopped by user."

            # ── Wait for form ──────────────────────────────────
            self.log("⏳ Waiting for login form…")
            user_el = self._wait_clickable_any(
                [
                    (
                        By.CSS_SELECTOR,
                        'input[name="username"], '
                        'input[name="email"], '
                        'input[autocomplete="username"]',
                    ),
                    (
                        By.CSS_SELECTOR,
                        'input[aria-label*="username" i], '
                        'input[aria-label*="email" i], '
                        'input[aria-label*="phone" i]',
                    ),
                ],
                timeout=20,
            )
            pass_el = self._wait_clickable_any(
                [
                    (
                        By.CSS_SELECTOR,
                        'input[name="password"], '
                        'input[name="pass"], '
                        'input[type="password"]',
                    ),
                ],
                timeout=10,
            )

            # ── Fast Enter credentials (copy/paste style) ─────────────
            self._fast_fill(user_el, username)
            self._fast_fill(pass_el, password)
            self._sleep(0.2, 0.4)
            if self.should_stop():
                return False, "Stopped by user."

            # ── Click Log In ───────────────────────────────────
            self.log("🔐 Clicking Log In…")
            login_btn = None
            try:
                login_btn = self._wait_clickable_any(
                    [
                        (
                            By.CSS_SELECTOR,
                            'button[type="submit"], '
                            'div[role="button"][aria-label="Log In"], '
                            'div[role="button"][aria-label="Log in"], '
                            'button[aria-label="Log In"], '
                            'button[aria-label="Log in"], '
                            'input[type="submit"]',
                        ),
                        (
                            By.XPATH,
                            '//button[@type="submit"] | '
                            '//*[@role="button"][normalize-space()="Log in" or normalize-space()="Log In"] | '
                            '//button[normalize-space()="Log in" or normalize-space()="Log In"]',
                        ),
                    ],
                    timeout=8,
                )
            except TimeoutException:
                pass

            if self.should_stop():
                return False, "Stopped by user."

            if login_btn is not None:
                try:
                    login_btn.click()
                except WebDriverException:
                    self.driver.execute_script("arguments[0].click();", login_btn)
            else:
                pass_el.send_keys(Keys.RETURN)
            self._sleep(2, 4)
            if self.should_stop():
                return False, "Stopped by user."

            # ── Wait for login / handle user-fixable gates ─────
            ok, err = self._wait_for_login_resolution()
            if not ok:
                return False, err

            # ── Dismiss popups (onetap / save info / notifications) ─
            self._handle_post_login_popups()
            if self.should_stop():
                return False, "Stopped by user."

            # ── Verify ─────────────────────────────────────────
            if self._verify_login():
                self.log("✅ Logged in successfully!")
                return True, "Login successful"
            return False, "Login verification failed — check credentials."

        except InterruptedError:
            return False, "Stopped by user."
        except TimeoutException:
            if self.should_stop():
                return False, "Stopped by user."
            return False, "Login page timed out. Check your connection."
        except Exception as exc:
            if self.should_stop():
                return False, "Stopped by user."
            return False, f"Login error: {str(exc)[:250]}"

    # ── login sub-routines ─────────────────────────────────────

    def _wait_clickable_any(
        self,
        locators: List[Tuple[str, str]],
        timeout: float = 10.0,
        check_aria_disabled: bool = True,
    ):
        """Return the first displayed, enabled element matching any locator."""
        def _probe(driver):
            if self.should_stop():
                raise InterruptedError("Stopped by user.")
            for by, sel in locators:
                try:
                    for el in driver.find_elements(by, sel):
                        if not (el.is_displayed() and el.is_enabled()):
                            continue
                        if check_aria_disabled and (
                            (el.get_attribute("aria-disabled") or "").lower() == "true"
                        ):
                            continue
                        return el
                except StaleElementReferenceException:
                    continue
            return False

        return WebDriverWait(self.driver, timeout, poll_frequency=0.2).until(_probe)

    def _accept_cookies(self):
        try:
            def _find_cookie(d):
                if self.should_stop():
                    raise InterruptedError("Stopped by user.")
                return EC.element_to_be_clickable((
                    By.XPATH,
                    "//button[contains(.,'Allow') or "
                    "contains(.,'Accept') or "
                    "contains(.,'Only allow essential')]",
                ))(d)

            btn = WebDriverWait(self.driver, 5, poll_frequency=0.2).until(_find_cookie)
            btn.click()
            self._sleep(1, 2)
            self.log("🍪 Cookie dialog dismissed")
        except TimeoutException:
            pass

    _GATE_URL_TOKENS = (
        "/accounts/login",
        "/auth_platform",
        "recaptcha",
        "captcha",
        "challenge",
        "checkpoint",
        "two_factor",
        "/accounts/suspended",
        "/accounts/disabled",
    )

    def _with_zero_implicit_wait(self, fn):
        """Run a DOM-probing helper with 0s implicit wait, then restore prior value."""
        try:
            prev_wait = self.driver.timeouts.implicit_wait
        except Exception:
            prev_wait = 0
        self.driver.implicitly_wait(0)
        try:
            return fn()
        finally:
            try:
                self.driver.implicitly_wait(prev_wait)
            except Exception:
                pass

    @staticmethod
    def _first_visible_text(driver, xpaths: List[str], max_len: int = 300) -> Optional[str]:
        for xp in xpaths:
            try:
                for el in driver.find_elements(By.XPATH, xp):
                    if el.is_displayed():
                        txt = el.text.strip()
                        if txt and len(txt) <= max_len:
                            return txt
            except Exception:
                continue
        return None

    def _check_login_errors(self, allow_generic_alert: bool = True) -> Optional[str]:
        """Detect fatal, non-user-fixable login errors (wrong password, locks, bans)."""
        def _probe():
            url = (self.driver.current_url or "").lower()
            if "/accounts/suspended" in url or "/accounts/disabled" in url:
                return "Account is suspended or disabled by Instagram."

            on_retryable_gate = any(
                tok in url for tok in ("two_factor", "2fa", "challenge", "checkpoint")
            )

            # Always fatal regardless of page
            always_fatal_xpaths = [
                '//p[@id="slfErrorAlert"]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "sorry, your password was incorrect")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "the username you entered")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "doesn\'t belong to an account")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "please wait a few minutes")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "try again later")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "temporarily locked")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "account has been disabled")]',
                '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "account has been suspended")]',
            ]
            txt = self._first_visible_text(self.driver, always_fatal_xpaths)
            if txt:
                self.log(f"❌ Instagram says: {txt}")
                return txt

            # Wrong credentials are fatal on login page, while code typos
            # on 2FA/challenge remain user-fixable.
            if not on_retryable_gate:
                login_fatal_xpaths = [
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "incorrect")]',
                ]
                txt = self._first_visible_text(self.driver, login_fatal_xpaths)
                if txt:
                    self.log(f"❌ Instagram says: {txt}")
                    return txt

                if allow_generic_alert and "/accounts/login" in url:
                    alert_txt = self._first_visible_text(
                        self.driver, ['//*[@role="alert"]']
                    )
                    if alert_txt:
                        self.log(f"❌ Instagram says: {alert_txt}")
                        return alert_txt

            return None

        return self._with_zero_implicit_wait(_probe)

    def _detect_user_action_gate(self) -> Optional[Tuple[str, str]]:
        """Detect login gates that only the user can solve in Firefox (CAPTCHA, 2FA, challenge)."""
        def _probe():
            url = (self.driver.current_url or "").lower()

            if "recaptcha" in url or "captcha" in url:
                return (
                    "recaptcha",
                    "⚠️ Action required: solve the reCAPTCHA in the Firefox window to resume.",
                )
            if "two_factor" in url or "2fa" in url:
                return (
                    "two_factor",
                    "⚠️ Action required: enter your 2FA code in the Firefox window to resume.",
                )
            if "challenge" in url or "checkpoint" in url:
                return (
                    "challenge",
                    "⚠️ Action required: finish the security check in the Firefox window to resume.",
                )

            # Check visible DOM indicators in case URL didn't change
            captcha_css = (
                'iframe[src*="recaptcha"], iframe[title*="reCAPTCHA" i], '
                '#recaptcha, .g-recaptcha'
            )
            try:
                for el in self.driver.find_elements(By.CSS_SELECTOR, captcha_css):
                    if el.is_displayed():
                        return (
                            "recaptcha",
                            "⚠️ Action required: solve the reCAPTCHA in the Firefox window to resume.",
                        )
            except Exception:
                pass

            if self._first_visible_text(
                self.driver,
                [
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "i\'m not a robot")]',
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "verify you are human")]',
                ],
            ):
                return (
                    "recaptcha",
                    "⚠️ Action required: solve the CAPTCHA in the Firefox window to resume.",
                )

            try:
                for el in self.driver.find_elements(
                    By.CSS_SELECTOR,
                    'input[name="verificationCode"], input[autocomplete="one-time-code"]',
                ):
                    if el.is_displayed():
                        return (
                            "two_factor",
                            "⚠️ Action required: enter your 2FA code in the Firefox window to resume.",
                        )
            except Exception:
                pass

            if self._first_visible_text(
                self.driver,
                [
                    '//*[self::p or self::span or self::div[not(*)] or self::h1 or self::h2][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "two-factor authentication")]',
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "enter the 6-digit code")]',
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "enter a security code")]',
                ],
            ):
                return (
                    "two_factor",
                    "⚠️ Action required: enter your 2FA code in the Firefox window to resume.",
                )

            if self._first_visible_text(
                self.driver,
                [
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "unusual login attempt")]',
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "suspicious login")]',
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "confirm it\'s you")]',
                    '//*[self::p or self::span or self::div[not(*)]][contains(translate(., "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"), "this was me")]',
                ],
            ):
                return (
                    "challenge",
                    "⚠️ Action required: finish the security check in the Firefox window to resume.",
                )

            if "/auth_platform" in url:
                return (
                    "auth_platform",
                    "⚠️ Action required: finish the verification check in the Firefox window to resume.",
                )

            return None

        return self._with_zero_implicit_wait(_probe)

    def _is_logged_in(self) -> bool:
        """True only when off login/gate URLs and authenticated session markers exist."""
        def _probe():
            url = (self.driver.current_url or "").lower()
            if any(tok in url for tok in self._GATE_URL_TOKENS):
                return False

            try:
                cookie = self.driver.get_cookie("ds_user_id")
                if cookie and cookie.get("value"):
                    return True
            except Exception:
                pass

            if "/accounts/onetap" in url:
                return True

            try:
                markers = self.driver.find_elements(
                    By.CSS_SELECTOR,
                    'svg[aria-label="Home"], a[href*="/direct/"], svg[aria-label="New post"]',
                )
                for el in markers:
                    if el.is_displayed():
                        return True
            except Exception:
                pass

            return False

        return self._with_zero_implicit_wait(_probe)

    def _wait_for_login_resolution(
        self,
        idle_timeout: float = 20.0,
        gate_timeout: float = 300.0,
    ) -> Tuple[bool, str]:
        """Wait for login completion, abort on fatal errors, or pause for user-fixable gates."""
        now = time.time()
        idle_deadline = now + idle_timeout
        gate_deadline: Optional[float] = None
        last_gate: Optional[str] = None

        while True:
            if self.should_stop():
                return False, "Stopped by user."

            try:
                if not self.driver.window_handles:
                    return False, "Browser window was closed."
            except WebDriverException:
                return False, "Browser window was closed."

            # Explicit fatal errors always abort immediately
            err = self._check_login_errors(allow_generic_alert=False)
            if err:
                return False, err

            gate = self._detect_user_action_gate()
            if gate is None:
                # Generic login-page alerts abort only when no verification gate is active
                err = self._check_login_errors(allow_generic_alert=True)
                if err:
                    return False, err

            if gate is not None:
                gate_key, gate_msg = gate
                if gate_deadline is None:
                    gate_deadline = time.time() + gate_timeout
                # Refresh post-gate redirect window so transition after solving can settle
                idle_deadline = time.time() + idle_timeout
                if gate_key != last_gate:
                    self._report_progress("VERIFY", None)
                    self.log(gate_msg)
                    last_gate = gate_key
                if time.time() >= gate_deadline:
                    return False, "Timed out waiting for manual verification in Firefox."
            else:
                if self._is_logged_in():
                    if last_gate is not None:
                        self._report_progress("LOGIN", None)
                        self.log("✅ Verification resolved — resuming process…")
                    return True, ""
                if time.time() >= idle_deadline:
                    return False, "Login verification failed — check credentials."

            self._sleep(0.8, 1.0)

    def _handle_post_login_popups(self):
        """Bypass 'Save info', 'onetap', notification popups immediately."""
        self._sleep(1, 2)
        xpaths = [
            "//*[(self::button or @role='button') and (contains(translate(., 'NOTNOW', 'notnow'), 'not now') or contains(., 'Not Now') or contains(., 'Not now'))]",
            "//button[contains(text(), 'Not now') or contains(text(), 'Not Now') or contains(text(), 'Save Info') or contains(text(), 'Save')]",
            "//div[@role='button'][contains(text(), 'Not now') or contains(text(), 'Not Now') or contains(text(), 'Save')]",
            "//div[text()='Not now' or text()='Not Now' or text()='Save']",
        ]
        for xp in xpaths:
            if self.should_stop():
                return
            try:
                elems = self.driver.find_elements(By.XPATH, xp)
                for el in elems:
                    if el.is_displayed():
                        self.driver.execute_script("arguments[0].click();", el)
                        self.log("🔕 Bypassed save login / onetap popup")
                        self._sleep(0.5, 1)
                        return
            except Exception:
                continue

        if "onetap" in self.driver.current_url.lower():
            self.log("🔕 Bypassing onetap screen")

    def _dismiss_popup(self, label: str, buttons: list):
        for txt in buttons:
            try:
                btn = WebDriverWait(self.driver, 3).until(
                    EC.element_to_be_clickable((
                        By.XPATH, f'//button[contains(text(),"{txt}")]'
                    ))
                )
                btn.click()
                self.log(f"🔕 Dismissed: {label}")
                return
            except TimeoutException:
                continue

    def _verify_login(self) -> bool:
        try:
            def _check(_d):
                if self.should_stop():
                    raise InterruptedError("Stopped by user.")
                return self._is_logged_in()

            WebDriverWait(self.driver, 10, poll_frequency=0.2).until(_check)
            return True
        except InterruptedError:
            return False
        except TimeoutException:
            return False if self.should_stop() else self._is_logged_in()

    # ═══════════════════════════════════════════════════════════
    #  PROFILE NAVIGATION
    # ═══════════════════════════════════════════════════════════

    def navigate_to_profile(self, target: str) -> Tuple[bool, str]:
        """Go to the target user's profile page."""
        if target.startswith("http"):
            username = urlparse(target).path.strip("/").split("/")[0]
        else:
            username = target.lstrip("@").strip("/").strip()

        url = f"{self.BASE_URL}/{username}/"
        try:
            self._report_progress("SCANNING", None)
            self.log(f"🔍 Navigating to @{username}…")
            self.driver.get(url)
            self._sleep(3, 5)

            src = self.driver.page_source.lower()
            if "sorry, this page isn't available" in src:
                return False, f"@{username} not found (404)"

            # ── Private profile detection ──────────────────────
            is_private = self._detect_private_profile()
            if is_private:
                self.log(f"🔒 @{username} is private. Follow them first to download.")
                return False, f"@{username} is a private profile."

            self.log(f"✅ Profile loaded: @{username}")
            return True, username

        except TimeoutException:
            return False, "Profile page timed out."
        except Exception as exc:
            return False, f"Navigation error: {str(exc)[:200]}"

    def _detect_private_profile(self) -> bool:
        """
        Detect if the current profile page is private using multiple strategies:
        1. Check for 'This profile is private' / 'This account is private' text
        2. Check for the lock SVG icon Instagram uses on private profiles
        3. Check for absence of post grid (no posts visible + private indicators)
        """
        try:
            # Strategy 1: Direct text search in page source
            src = self.driver.page_source
            src_lower = src.lower()
            private_phrases = [
                "this account is private",
                "this profile is private",
                "follow to see their photos and videos",
            ]
            for phrase in private_phrases:
                if phrase in src_lower:
                    return True

            # Strategy 2: Look for the lock icon SVG that Instagram shows
            # on private profiles (circle + padlock path)
            try:
                lock_svgs = self.driver.find_elements(
                    By.CSS_SELECTOR,
                    'svg[viewBox="0 0 96 96"]'
                )
                for svg in lock_svgs:
                    try:
                        paths = svg.find_elements(By.TAG_NAME, "path")
                        for path in paths:
                            d = path.get_attribute("d") or ""
                            if "60.931" in d and "70.001" in d:
                                return True
                    except StaleElementReferenceException:
                        continue
            except Exception:
                pass

            # Strategy 3: Look for the span text with private message
            try:
                spans = self.driver.find_elements(
                    By.XPATH,
                    '//span[contains(text(), "This profile is private") or '
                    'contains(text(), "This Account is Private") or '
                    'contains(text(), "This account is private")]'
                )
                if spans:
                    return True
            except Exception:
                pass

            return False

        except Exception:
            return False

    # ═══════════════════════════════════════════════════════════
    #  SCROLL & COLLECT POSTS
    # ═══════════════════════════════════════════════════════════

    def collect_all_posts(self) -> int:
        """Scroll through the profile grid and collect every post link."""
        self.log("Scrolling profile to collect all posts...")
        posts: Set[str] = set()
        last_new_time = time.time()
        scroll_n = 0

        while True:
            if self.should_stop():
                self.log("Stop requested during collection")
                break

            # grab visible links
            found = self._visible_post_links()
            before = len(posts)
            posts.update(found)
            delta = len(posts) - before

            if delta > 0:
                last_new_time = time.time()
                self.log(f"+{delta} posts (total {len(posts)})")

            # 15s timeout check if no new posts have been found
            if time.time() - last_new_time >= 15.0:
                self.log("No new content found in 15 seconds. Proceeding to download...")
                break

            # scroll
            scroll_n += 1
            self.driver.execute_script("window.scrollBy(0, window.innerHeight * 0.85);")
            self._sleep(0.6, 1.2)

            # micro-jitter every 6 scrolls
            if scroll_n % 6 == 0:
                self.driver.execute_script(f"window.scrollBy(0,{random.randint(-80, -30)});")
                self._sleep(0.3, 0.6)
                self.driver.execute_script(f"window.scrollBy(0,{random.randint(40, 90)} );")
                self._sleep(0.3, 0.5)

        # categorise
        for href in posts:
            pid = self._post_id(href)
            info = {"url": href, "id": pid}
            if "/reel/" in href or "/reels/" in href:
                self.reel_posts.append(info)
            else:
                self.image_posts.append(info)

        self.log(
            f"Collection done -> "
            f"{len(self.image_posts)} image posts, "
            f"{len(self.reel_posts)} reels"
        )
        return len(posts)

    def _visible_post_links(self) -> Set[str]:
        links: Set[str] = set()
        try:
            elems = self.driver.find_elements(
                By.CSS_SELECTOR, 'a[href*="/p/"], a[href*="/reel/"]'
            )
            for a in elems:
                try:
                    href = a.get_attribute("href")
                    if href and ("/p/" in href or "/reel/" in href):
                        links.add(href)
                except StaleElementReferenceException:
                    continue
        except Exception as exc:
            self.log(f"⚠️  Link scan error: {str(exc)[:100]}")
        return links

    # ═══════════════════════════════════════════════════════════
    #  IMAGE POST PROCESSING
    # ═══════════════════════════════════════════════════════════

    def process_image_posts(self, dm: DownloadManager):
        total = len(self.image_posts)
        self.log(f"Processing {total} image posts...")

        for i, post in enumerate(self.image_posts):
            if self.should_stop():
                break
            self.post_count += 1
            self._rate_check()

            self._report_progress("IMAGES", i / max(1, total), self._dm_stats(dm))
            self.log(f"[{i + 1}/{total}] Opening post {post['id']}...")
            try:
                self.driver.get(post["url"])
                self._sleep(0.4, 0.8)

                n = self._collect_images(post["id"], dm)
                self._check_post_video(post["id"], dm)
                self.log(f"    Saved {n} image(s) from post {post['id']}")
                self._report_progress("IMAGES", (i + 1) / max(1, total), self._dm_stats(dm))

            except Exception as exc:
                if self.should_stop():
                    break
                self.log(f"    Error: {str(exc)[:150]}")

            self._sleep(0.3, 0.6)

    def _collect_images(self, pid: str, dm: DownloadManager) -> int:
        """Walk through a (possibly carousel) post and download images instantly."""
        collected = 0
        seen: Set[str] = set()

        # Wait briefly for page images to exist, but NEVER fail or skip the post
        try:
            WebDriverWait(self.driver, 3).until(
                EC.presence_of_element_located((
                    By.CSS_SELECTOR, 'img[src*="instagram"], img[src*="fbcdn"], article, main'
                ))
            )
        except Exception:
            pass

        for _ in range(30):
            if self.should_stop():
                break

            images = self._main_post_images()
            for src in images:
                if src not in seen and self._valid_img(src):
                    seen.add(src)
                    if dm.download_image(src, pid, collected):
                        collected += 1

            if not self._carousel_next():
                break

            self._sleep(0.15, 0.3)

        return collected

    def _main_post_images(self) -> List[str]:
        """Return high-res post media image URLs via JS (excluding avatars, icons, and suggestions)."""
        try:
            return self.driver.execute_script("""
                const imgs = [];
                const container = document.querySelector('article') || document.querySelector('main') || document.body;

                const blockedUrlTokens = [
                    '150x150', 's150x150', 'p150x150',
                    's64x64', 's128x128', '44x44', 's44x44',
                    '224x224', 's224x224', 'p224x224',
                    '240x240', 's240x240',
                    'static.cdninstagram.com', '/rsrc.php/',
                    '44884218_345707102882519_2446069589734326272_n'
                ];

                container.querySelectorAll('img').forEach(img => {
                    // Never grab profile header avatars
                    if (img.closest('header')) return;

                    // Skip profile picture alt tags
                    const alt = (img.getAttribute('alt') || '').toLowerCase();
                    if (alt.includes('profile picture') || alt.includes('profile photo')) return;

                    // Skip suggested / related sections
                    let isSuggested = false;
                    let p = img.parentElement;
                    for (let i = 0; i < 12; i++) {
                        if (!p) break;
                        const txt = (p.innerText || '').toLowerCase();
                        if (txt.includes('more posts') || txt.includes('suggested for you') || txt.includes('related accounts')) {
                            isSuggested = true;
                            break;
                        }
                        p = p.parentElement;
                    }
                    if (isSuggested) return;

                    // Skip tiny rendered UI icons & comment/user avatars (e.g. 24x24, 32x32, 44x44)
                    const rect = img.getBoundingClientRect();
                    if (rect.width > 0 && rect.height > 0 && rect.width < 120 && rect.height < 120) {
                        return;
                    }

                    // Skip circular avatar wrappers (border-radius: 50% on small elements)
                    if (rect.width > 0 && rect.width <= 150) {
                        const br = window.getComputedStyle(img).borderRadius || '';
                        if (br === '50%' || parseFloat(br) >= (rect.width / 2 - 2)) {
                            return;
                        }
                    }

                    // Skip loaded images whose natural dimensions are thumbnail/avatar-sized (e.g. 224x224)
                    if (img.complete && img.naturalWidth > 0 && img.naturalWidth <= 250 && img.naturalHeight <= 250) {
                        return;
                    }

                    const src = img.getAttribute('src') || '';
                    if (!src) return;
                    const srcLow = src.toLowerCase();
                    if (!(srcLow.includes('instagram') || srcLow.includes('fbcdn') || srcLow.includes('cdninstagram'))) {
                        return;
                    }
                    for (const tok of blockedUrlTokens) {
                        if (srcLow.includes(tok)) return;
                    }
                    imgs.push(src);
                });
                return imgs;
            """) or []
        except Exception:
            return []

    @staticmethod
    def _valid_img(src: str) -> bool:
        if not src:
            return False
        low = src.lower()
        for skip in (
            "150x150", "s150x150", "p150x150",
            "s64x64", "s128x128", "44x44", "s44x44",
            "224x224", "s224x224", "p224x224",
            "240x240", "s240x240",
            "static.cdninstagram.com", "/rsrc.php/",
            "44884218_345707102882519_2446069589734326272_n",
        ):
            if skip in low:
                return False
        return any(d in low for d in ("instagram", "fbcdn", "cdninstagram"))

    def _carousel_next(self) -> bool:
        """Click carousel 'Next' arrow instantly via JS in 1ms."""
        try:
            return bool(self.driver.execute_script("""
                const sel = 'button[aria-label="Next"], button._afxw, button[aria-label="Go Forward"], div._aaqg button';
                const btn = document.querySelector(sel);
                if (btn && btn.offsetWidth > 0 && btn.offsetHeight > 0) {
                    btn.click();
                    return true;
                }
                return false;
            """))
        except Exception:
            return False

    def _check_post_video(self, pid: str, dm: DownloadManager):
        """If an image-post also contains embedded video, grab it."""
        try:
            for vid in self.driver.find_elements(
                By.CSS_SELECTOR,
                "article video, div[role='presentation'] video",
            ):
                try:
                    src = vid.get_attribute("src")
                    if src and src.startswith("http"):
                        dm.download_reel(src, f"{pid}_vid")
                    elif src and src.startswith("blob:"):
                        self.log(
                            f"    📹 Blob video in {pid} — "
                            f"trying page-data extraction…"
                        )
                        real = self._video_from_page(pid)
                        if real:
                            dm.download_reel(real, f"{pid}_vid")
                except StaleElementReferenceException:
                    continue
        except Exception:
            pass

    # ═══════════════════════════════════════════════════════════
    #  REEL POST PROCESSING
    # ═══════════════════════════════════════════════════════════

    def process_reel_posts(self, dm: DownloadManager):
        total = len(self.reel_posts)
        self.log(f"\n🎬 Processing {total} reel posts…")

        for i, reel in enumerate(self.reel_posts):
            if self.should_stop():
                break
            self.post_count += 1
            self._rate_check()

            self._report_progress("REELS", i / max(1, total), self._dm_stats(dm))
            self.log(f"\n🎥 [{i + 1}/{total}] Opening reel {reel['id']}…")
            try:
                self.driver.get(reel["url"])
                self._sleep(3, 5)

                url = self._best_reel_url(reel["id"])
                if url:
                    dm.download_reel(url, reel["id"])
                else:
                    self.log(f"    ⚠️  Could not extract video for {reel['id']}")
                self._report_progress("REELS", (i + 1) / max(1, total), self._dm_stats(dm))
            except Exception as exc:
                if self.should_stop():
                    break
                self.log(f"    ❌ Error: {str(exc)[:150]}")

            self._sleep(2, 4)

    def _best_reel_url(self, rid: str) -> Optional[str]:
        """Try several strategies to get the best-quality reel URL."""

        # 1 – direct <video> src
        try:
            vid = WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "video"))
            )
            s = vid.get_attribute("src")
            if s and s.startswith("http"):
                self.log(f"    🎯 Direct video src found")
                return s
        except TimeoutException:
            pass

        # 2 – <video><source> elements
        try:
            best, best_q = None, 0
            for src_el in self.driver.find_elements(
                By.CSS_SELECTOR, "video source"
            ):
                s = src_el.get_attribute("src")
                if s and ".mp4" in s:
                    q = self._guess_quality(s)
                    if q > best_q:
                        best_q, best = q, s
            if best:
                self.log("    🎯 Best <source> element selected")
                return best
        except Exception:
            pass

        # 3 – embedded page JSON / og:video
        url = self._video_from_page(rid)
        if url:
            return url

        # 4 – performance resource entries
        url = self._video_from_perf(rid)
        if url:
            return url

        return None

    # ── video extraction helpers ───────────────────────────────

    def _video_from_page(self, pid: str) -> Optional[str]:
        """Scrape video URL from meta tags / inline JSON."""
        try:
            for m in self.driver.find_elements(
                By.CSS_SELECTOR, 'meta[property="og:video"]'
            ):
                c = m.get_attribute("content")
                if c and ".mp4" in c:
                    self.log(f"    🎯 og:video meta for {pid}")
                    return c

            page = self.driver.page_source
            patterns = [
                r'"video_url"\s*:\s*"([^"]+\.mp4[^"]*)"',
                r'"src"\s*:\s*"(https?://[^"]+\.mp4[^"]*)"',
                r'"video_versions"\s*:\s*\[.*?"url"\s*:\s*"([^"]+)"',
            ]
            best, best_sz = None, 0
            for pat in patterns:
                for raw in re.findall(pat, page):
                    u = raw.replace("\\u0026", "&").replace("\\/", "/")
                    if u.startswith("http"):
                        sz = self._head_size(u)
                        if sz > best_sz:
                            best_sz, best = sz, u
            if best:
                self.log(
                    f"    🎯 Page-data video ({best_sz // 1024} KB)"
                )
                return best
        except Exception:
            pass
        return None

    def _video_from_perf(self, pid: str) -> Optional[str]:
        """Check performance.getEntriesByType('resource') for mp4."""
        try:
            entries = self.driver.execute_script("""
                return performance.getEntriesByType('resource')
                    .filter(e => e.name.includes('.mp4') ||
                                 e.name.includes('/video/'))
                    .map(e => ({url: e.name, size: e.transferSize || 0}));
            """)
            if entries:
                entries.sort(key=lambda x: x.get("size", 0), reverse=True)
                self.log(
                    f"    🎯 Network resource ({len(entries)} mp4 candidates)"
                )
                return entries[0]["url"]
        except Exception:
            pass
        return None

    @staticmethod
    def _guess_quality(url: str) -> int:
        for r in (1080, 720, 480, 360):
            if str(r) in url:
                return r
        return 500

    @staticmethod
    def _head_size(url: str) -> int:
        try:
            r = http_requests.head(
                url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
                        "Gecko/20100101 Firefox/128.0"
                    ),
                    "Referer": "https://www.instagram.com/",
                },
                timeout=10,
                allow_redirects=True,
            )
            return int(r.headers.get("content-length", 0))
        except Exception:
            return 0

    # ── Misc helpers ───────────────────────────────────────────

    @staticmethod
    def _post_id(url: str) -> str:
        """Extract the actual post/reel code from a URL.

        Handles both formats:
          - https://instagram.com/p/CODE123/
          - https://instagram.com/username/p/CODE123/
          - https://instagram.com/reel/CODE123/
        """
        try:
            parts = urlparse(url).path.strip("/").split("/")
            # Find 'p' or 'reel'/'reels' and take the NEXT segment
            for i, segment in enumerate(parts):
                if segment in ("p", "reel", "reels") and i + 1 < len(parts):
                    code = parts[i + 1]
                    if code:  # non-empty
                        return code
        except Exception:
            pass
        return f"unk_{random.randint(1000, 9999)}"

    # ═══════════════════════════════════════════════════════════
    #  HIGHLIGHTS COLLECTION & PROCESSING
    # ═══════════════════════════════════════════════════════════

    def collect_all_highlights(self) -> int:
        """Collect all story highlights from the top of the target profile page."""
        self.log("Scanning profile for highlights…")
        seen_ids: Set[str] = set()
        self.highlights = []
        no_new_clicks = 0

        for _ in range(25):
            if self.should_stop():
                break

            items = self._visible_highlight_links()
            added = 0
            for item in items:
                hid = item["id"]
                if hid not in seen_ids:
                    seen_ids.add(hid)
                    self.highlights.append(item)
                    added += 1

            if added > 0:
                no_new_clicks = 0
            else:
                no_new_clicks += 1

            if not self._highlights_tray_next() or no_new_clicks >= 2:
                break

            self._sleep(0.5, 0.9)

        self.log(f"Found {len(self.highlights)} highlight(s)")
        return len(self.highlights)

    def _visible_highlight_links(self) -> List[Dict]:
        """Extract visible highlight IDs, URLs, and titles from the profile tray."""
        try:
            return self.driver.execute_script("""
                const out = [];
                document.querySelectorAll('a[href*="/stories/highlights/"]').forEach(a => {
                    const href = a.getAttribute('href') || '';
                    const m = href.match(/\\/stories\\/highlights\\/(\\d+)/);
                    if (!m) return;
                    const id = m[1];
                    let title = '';
                    const aria = a.getAttribute('aria-label') || '';
                    const am = aria.match(/^View\\s+(.+?)\\s+highlight$/i);
                    if (am) {
                        title = am[1].trim();
                    } else {
                        for (const sp of a.querySelectorAll('span')) {
                            const t = (sp.innerText || '').trim();
                            if (t) { title = t; break; }
                        }
                    }
                    const fullUrl = a.href || ('https://www.instagram.com/stories/highlights/' + id + '/');
                    out.push({ id, url: fullUrl, title });
                });
                return out;
            """) or []
        except Exception:
            return []

    def _highlights_tray_next(self) -> bool:
        """Click the 'Next' arrow on the profile highlights tray if visible."""
        try:
            return bool(self.driver.execute_script("""
                const firstLink = document.querySelector('a[href*="/stories/highlights/"]');
                if (!firstLink) return false;
                let tray = firstLink.parentElement;
                for (let i = 0; i < 7; i++) {
                    if (!tray) break;
                    const btn = tray.querySelector(
                        'button[aria-label="Next"], div[role="button"][aria-label="Next"]'
                    );
                    if (btn && btn.offsetWidth > 0 && btn.offsetHeight > 0 && !btn.disabled) {
                        btn.click();
                        return true;
                    }
                    tray = tray.parentElement;
                }
                return false;
            """))
        except Exception:
            return False

    def process_highlights(self, dm: DownloadManager):
        """Open each collected highlight and download all photo/video slides."""
        total = len(self.highlights)
        if total == 0:
            return

        self.log(f"\n✨ Processing {total} highlight(s)…")

        for i, hl in enumerate(self.highlights):
            if self.should_stop():
                break

            hid = hl["id"]
            title = hl.get("title", "")
            label = f"{title} ({hid})" if title else hid
            self._report_progress("HIGHLIGHTS", i / max(1, total), self._dm_stats(dm))
            self.log(f"\n✨ [{i + 1}/{total}] Opening highlight: {label}")

            try:
                self.driver.get(hl["url"])
                self._sleep(1.5, 2.5)

                # Confirm "View story" splash if Instagram prompts
                self._click_view_story_prompt()

                seen_media: Set[str] = set()
                seen_perf_urls: Set[str] = set()
                slide_idx = 0
                stalls = 0

                for _ in range(120):
                    if self.should_stop():
                        break

                    cur_url = self.driver.current_url or ""
                    if hid not in cur_url:
                        # Story viewer moved on to the next highlight or back to profile
                        break

                    # Pause auto-advance countdown so slide doesn't skip mid-download
                    self._pause_highlight_playback()

                    media = self._extract_active_highlight_media(hid, seen_perf_urls)
                    if media:
                        kind, media_url, fallback_img = media
                        if media_url not in seen_media:
                            seen_media.add(media_url)
                            if kind == "video":
                                ok = dm.download_highlight_video(media_url, hid, slide_idx, title)
                                if not ok and fallback_img and fallback_img not in seen_media:
                                    seen_media.add(fallback_img)
                                    ok = dm.download_highlight_image(fallback_img, hid, slide_idx, title)
                            else:
                                ok = dm.download_highlight_image(media_url, hid, slide_idx, title)
                            if ok:
                                slide_idx += 1
                                self._report_progress(
                                    "HIGHLIGHTS",
                                    (i + 0.5) / max(1, total),
                                    self._dm_stats(dm),
                                )
                            stalls = 0
                        else:
                            stalls += 1
                    else:
                        stalls += 1

                    if stalls >= 3:
                        break

                    if not self._highlight_next():
                        break

                    self._sleep(0.5, 0.9)

                self.log(f"    Saved {slide_idx} highlight item(s) from {label}")
                self._report_progress("HIGHLIGHTS", (i + 1) / max(1, total), self._dm_stats(dm))

            except Exception as exc:
                if self.should_stop():
                    break
                self.log(f"    Highlight error ({label}): {str(exc)[:150]}")

            self._sleep(0.6, 1.2)

    def _click_view_story_prompt(self):
        """Dismiss 'View story' confirmation gate if Instagram shows one."""
        try:
            clicked = self.driver.execute_script("""
                const btns = document.querySelectorAll('button, div[role="button"]');
                for (const b of btns) {
                    const t = (b.innerText || '').trim().toLowerCase();
                    if (t === 'view story' && b.offsetWidth > 0 && b.offsetHeight > 0) {
                        b.click();
                        return true;
                    }
                }
                return false;
            """)
            if clicked:
                self._sleep(1.0, 1.8)
        except Exception:
            pass

    def _pause_highlight_playback(self):
        """Pause the highlight auto-advance timer if currently playing."""
        try:
            self.driver.execute_script("""
                const svg = document.querySelector('section svg[aria-label="Pause"]');
                if (svg) {
                    const btn = svg.closest('button, div[role="button"]');
                    if (btn && btn.offsetWidth > 0 && btn.offsetHeight > 0) {
                        btn.click();
                    }
                }
            """)
        except Exception:
            pass

    def _highlight_next(self) -> bool:
        """Advance to the next slide inside the story/highlight viewer."""
        try:
            return bool(self.driver.execute_script("""
                const candidates = [
                    'section button[aria-label="Next"]',
                    'section div[role="button"][aria-label="Next"]',
                    'button[aria-label="Next"]',
                    'div[role="button"][aria-label="Next"]'
                ];
                for (const sel of candidates) {
                    for (const el of document.querySelectorAll(sel)) {
                        if (el.offsetWidth > 0 && el.offsetHeight > 0 && !el.disabled) {
                            el.click();
                            return true;
                        }
                    }
                }
                const svg = document.querySelector('section svg[aria-label="Next"]');
                if (svg) {
                    const btn = svg.closest('button, div[role="button"]');
                    if (btn && btn.offsetWidth > 0 && btn.offsetHeight > 0) {
                        btn.click();
                        return true;
                    }
                }
                return false;
            """))
        except Exception:
            return False

    @staticmethod
    def _is_audio_only_cdn_url(url: str) -> bool:
        """Check Instagram CDN efg param to skip audio-only DASH streams."""
        try:
            for k, v in parse_qsl(urlsplit(url).query):
                if k == "efg":
                    padded = v + "=" * (-len(v) % 4)
                    decoded = base64.b64decode(padded).decode("utf-8", errors="ignore").lower()
                    has_video_tag = any(
                        t in decoded for t in ("video", "avc", "hev", "hvc", "vp09", "vp9", "av01")
                    )
                    has_audio_tag = any(
                        t in decoded for t in ("audio", "heaac", "mp4a", "dash_r2a", "aac")
                    )
                    if has_audio_tag and not has_video_tag:
                        return True
        except Exception:
            pass
        return False

    @staticmethod
    def _probe_mp4_has_video(url: str) -> Optional[bool]:
        """Fetch first 64KB of a CDN MP4 to detect audio-only streams before full download.

        Returns False if moov header confirms audio-only, True if video boxes found,
        or None if inconclusive (e.g. moov at EOF or network error).
        """
        try:
            r = http_requests.get(
                url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
                        "Gecko/20100101 Firefox/128.0"
                    ),
                    "Referer": "https://www.instagram.com/",
                    "Range": "bytes=0-65535",
                },
                timeout=8,
            )
            data = r.content or b""
            if any(m in data for m in (b"vide", b"avc1", b"hev1", b"hvc1", b"vp09", b"av01", b"mp4v")):
                return True
            if b"moov" in data and any(m in data for m in (b"soun", b"mp4a")):
                return False
        except Exception:
            pass
        return None

    def _pick_best_perf_video(
        self, entries: List[Dict], seen_clean_urls: Optional[Set[str]] = None
    ) -> Optional[str]:
        """Pick the earliest unseen non-audio video URL without swallowing future slide prefetches."""
        if not entries:
            return None

        seen = seen_clean_urls if seen_clean_urls is not None else set()
        # Preserve chronological fetch order (earliest startTime first)
        ordered = sorted(entries, key=lambda e: e.get("startTime", 0) or 0)

        candidates: Dict[str, tuple] = {}
        for e in ordered:
            raw = e.get("url") or ""
            if not raw:
                continue
            clean = self._strip_byte_range(raw)
            if clean in seen:
                continue
            if self._is_audio_only_cdn_url(raw):
                seen.add(clean)
                continue
            start_t = e.get("startTime", 0) or 0
            sz = e.get("size", 0) or 0
            if clean not in candidates:
                candidates[clean] = [raw, sz, start_t]
            else:
                candidates[clean][1] = max(candidates[clean][1], sz)

        if not candidates:
            return None

        # Verify candidates chronologically so audio-only tracks are skipped and marked seen,
        # while prefetched future-slide videos remain untouched in seen_clean_urls.
        verified = []
        earliest_video_t: Optional[float] = None
        for clean, (raw, tsize, start_t) in candidates.items():
            if earliest_video_t is not None and (start_t - earliest_video_t) > 500.0:
                break
            probe = self._probe_mp4_has_video(clean)
            if probe is False:
                seen.add(clean)
                continue
            if earliest_video_t is None:
                earliest_video_t = start_t
            head_sz = self._head_size(clean)
            if head_sz > 0:
                verified.append((head_sz, clean, clean))
            else:
                verified.append((tsize, raw, clean))

        if not verified:
            return None

        verified.sort(key=lambda x: x[0], reverse=True)
        _, chosen_url, chosen_clean = verified[0]
        seen.add(chosen_clean)
        return chosen_url

    @staticmethod
    def _strip_byte_range(url: str) -> str:
        """Remove MSE DASH bytestart/byteend query params while preserving query encoding."""
        try:
            parts = urlsplit(url)
            kept = [
                part for part in parts.query.split("&")
                if part and part.split("=", 1)[0].lower() not in ("bytestart", "byteend")
            ]
            return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), parts.fragment))
        except Exception:
            return url

    def _extract_active_highlight_media(
        self, hid: str, seen_perf_urls: Set[str]
    ) -> Optional[Tuple[str, str, Optional[str]]]:
        """Extract ('video' | 'image', url, fallback_img) from the active highlight card."""
        try:
            info = self.driver.execute_script("""
                const root = document.querySelector('section') || document.body;

                // Find the largest visible video in the active story card (ignore tiny previews)
                let bestVid = null;
                let bestVidArea = 0;
                root.querySelectorAll('video').forEach(v => {
                    const r = v.getBoundingClientRect();
                    if (r.width >= 200 && r.height >= 260) {
                        const area = r.width * r.height;
                        if (area > bestVidArea) {
                            bestVidArea = area;
                            let src = v.currentSrc || v.getAttribute('src') || '';
                            if (!src) {
                                const sEl = v.querySelector('source');
                                if (sEl) src = sEl.getAttribute('src') || '';
                            }
                            bestVid = {
                                src,
                                videoWidth: v.videoWidth || 0,
                                readyState: v.readyState || 0
                            };
                        }
                    }
                });

                // Find the largest visible high-res image in the active card (ignore sidebar previews & avatars)
                let bestImg = null;
                let bestImgArea = 0;
                const blocked = [
                    '150x150', 's150x150', 'p150x150',
                    's64x64', 's128x128', '44x44', 's44x44',
                    '224x224', 's224x224', 'p224x224',
                    'static.cdninstagram.com', '/rsrc.php/',
                    '44884218_345707102882519_2446069589734326272_n'
                ];
                root.querySelectorAll('img').forEach(img => {
                    if (img.closest('header')) return;
                    const alt = (img.getAttribute('alt') || '').toLowerCase();
                    if (alt.includes('profile picture') || alt.includes('profile photo')) return;
                    const r = img.getBoundingClientRect();
                    if (r.width < 200 || r.height < 260) return;
                    const src = img.getAttribute('src') || '';
                    if (!src) return;
                    const low = src.toLowerCase();
                    if (!(low.includes('instagram') || low.includes('fbcdn') || low.includes('cdninstagram'))) return;
                    for (const tok of blocked) {
                        if (low.includes(tok)) return;
                    }
                    const area = r.width * r.height;
                    if (area > bestImgArea) {
                        bestImgArea = area;
                        bestImg = src;
                    }
                });

                return { video: bestVid, image: bestImg };
            """) or {}
        except Exception:
            info = {}

        vid = info.get("video")
        img = info.get("image")

        # Give an active video stream a moment to decode dimensions if still loading
        if vid and vid.get("videoWidth", 0) == 0 and vid.get("readyState", 0) == 0:
            self._sleep(0.4, 0.6)
            try:
                vid = self.driver.execute_script("""
                    const root = document.querySelector('section') || document.body;
                    for (const v of root.querySelectorAll('video')) {
                        const r = v.getBoundingClientRect();
                        if (r.width >= 200 && r.height >= 260) {
                            let src = v.currentSrc || v.getAttribute('src') || '';
                            if (!src) {
                                const sEl = v.querySelector('source');
                                if (sEl) src = sEl.getAttribute('src') || '';
                            }
                            return { src, videoWidth: v.videoWidth || 0, readyState: v.readyState || 0 };
                        }
                    }
                    return null;
                """) or vid
            except Exception:
                pass

        fallback_img = img if (img and self._valid_img(img)) else None

        # A video with decoded video frames (or no underlying photo) is treated as video;
        # audio-only music overlays on photo stories have videoWidth == 0 alongside a large image.
        if vid and (vid.get("videoWidth", 0) > 0 or not fallback_img):
            vsrc = vid.get("src") or ""
            if vsrc.startswith("http"):
                return ("video", vsrc, fallback_img)

            # Check performance entries for unseen MSE/blob video streams (wait briefly if still registering)
            for attempt in range(2):
                try:
                    entries = self.driver.execute_script("""
                        return performance.getEntriesByType('resource')
                            .filter(e => e.name.includes('.mp4') || e.name.includes('/video/'))
                            .map(e => ({
                                url: e.name,
                                size: e.transferSize || 0,
                                startTime: e.startTime || 0
                            }));
                    """) or []
                    best_perf = self._pick_best_perf_video(entries, seen_perf_urls)
                    if best_perf:
                        return ("video", best_perf, fallback_img)
                except Exception:
                    pass
                if attempt == 0:
                    self._sleep(0.35, 0.5)

            page_vid = self._video_from_page(hid)
            if page_vid:
                return ("video", page_vid, fallback_img)

        if fallback_img:
            return ("image", fallback_img, None)

        return None

    # ═══════════════════════════════════════════════════════════
    #  MAIN ENTRY POINT
    # ═══════════════════════════════════════════════════════════

    def run(
        self,
        username: str,
        password: str,
        target: str,
        download_order: str = "images_first",
        base_dir: str = ".",
        custom_download_dir: str = "",
    ) -> bool:
        """Full execution pipeline."""
        try:
            # 1 – browser
            if not self.setup_browser():
                return False
            if self.should_stop():
                return False

            # 2 – login
            ok, msg = self.login(username, password)
            if self.should_stop():
                return False
            if not ok:
                self.log(f"❌ Login failed: {msg}")
                return False
            self._sleep(2, 4)
            if self.should_stop():
                return False

            # 3 – profile
            ok, result = self.navigate_to_profile(target)
            if self.should_stop():
                return False
            if not ok:
                self.log(f"❌ {result}")
                return False
            target_user = result

            # 4 – download manager
            dm = DownloadManager(
                base_dir,
                target_user,
                self.log,
                stop_flag=self.stop_flag,
                on_update=lambda: self._report_progress(
                    self._current_phase,
                    self._current_fraction,
                    self._dm_stats(dm),
                ),
                custom_dir=custom_download_dir,
            )
            self.download_manager = dm
            dm.start_timer()

            # 5 – always collect highlights while still at the top of the profile page
            self.collect_all_highlights()
            if self.should_stop():
                self.log(dm.get_summary())
                return False

            # 6 – execute selected download priority (highlights always included)
            if download_order == "highlights_first":
                self.log("\n📋 Order: Highlights → Images → Reels")
                had_highlights = bool(self.highlights)
                if had_highlights:
                    self.process_highlights(dm)
                    if self.should_stop():
                        self.log(dm.get_summary())
                        return False
                    ok, _ = self.navigate_to_profile(target)
                    if not ok or self.should_stop():
                        self.log(dm.get_summary())
                        return ok

                self.collect_all_posts()
                if self.should_stop():
                    self.log(dm.get_summary())
                    return False
                self.process_image_posts(dm)
                if not self.should_stop():
                    self.process_reel_posts(dm)

            else:
                self.collect_all_posts()
                if self.should_stop():
                    self.log(dm.get_summary())
                    return False

                if download_order == "reels_first":
                    self.log("\n📋 Order: Reels → Images → Highlights")
                    self.process_reel_posts(dm)
                    if not self.should_stop():
                        self.process_image_posts(dm)
                else:
                    self.log("\n📋 Order: Images → Reels → Highlights")
                    self.process_image_posts(dm)
                    if not self.should_stop():
                        self.process_reel_posts(dm)

                if not self.should_stop():
                    self.process_highlights(dm)

            # 7 – summary
            total_posts = len(self.image_posts) + len(self.reel_posts)
            self._report_progress("DONE", 1.0, self._dm_stats(dm))
            self.log(dm.get_summary(total_posts))
            return True

        except Exception as exc:
            if not self.should_stop():
                self.log(f"❌ Critical error: {str(exc)[:300]}")
            return False

        finally:
            self.cleanup()

    def _shutdown_driver(self, drv, log_closing: bool = True):
        """Shut down Selenium driver cleanly, killing geckodriver if quit hangs."""
        if drv is None:
            return
        if log_closing:
            self.log("🧹 Closing browser…")
        proc = None
        try:
            svc = getattr(drv, "service", None)
            proc = getattr(svc, "process", None) if svc else None
        except Exception:
            pass

        done = threading.Event()
        def _quit():
            try:
                drv.quit()
            except Exception:
                pass
            finally:
                done.set()

        t = threading.Thread(target=_quit, daemon=True)
        t.start()
        if not done.wait(timeout=1.5):
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.kill()
                except Exception:
                    pass

    def force_stop(self):
        """Stop execution and terminate any active Firefox/geckodriver session."""
        if self.stop_flag is not None and hasattr(self.stop_flag, "set"):
            self.stop_flag.set()
        with self._driver_lock:
            drv = self.driver
            self.driver = None
        if drv is not None:
            self._shutdown_driver(drv, log_closing=False)

    def cleanup(self):
        with self._driver_lock:
            drv = self.driver
            self.driver = None
        self._shutdown_driver(drv, log_closing=True)
