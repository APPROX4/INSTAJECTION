"""
INSTAJECTION — Media Download Manager.
Handles file downloads with retry logic, smart naming, duplicate detection,
directory management, and progress/time tracking.
"""

import re
import time
import requests
from pathlib import Path
from PIL import Image


class DownloadManager:
    """Downloads media files with retry, deduplication, and smart naming."""

    def __init__(
        self,
        base_dir: str,
        target_username: str,
        log_callback=None,
        stop_flag=None,
        on_update=None,
        custom_dir: str = "",
    ):
        self.target_username = self._sanitize(target_username)
        custom = str(custom_dir or "").strip()
        if custom:
            chosen = Path(custom)
            if (
                chosen.name
                and self._sanitize(chosen.name).casefold()
                == self.target_username.casefold()
            ):
                # User pointed directly at the target's existing folder
                self.base_dir = chosen
            else:
                self.base_dir = chosen / self.target_username
        else:
            self.base_dir = Path(base_dir) / "downloads" / self.target_username
        self.images_dir = self.base_dir / "images"
        self.reels_dir = self.base_dir / "reels"
        self.log = log_callback or print
        self.stop_flag = stop_flag
        self.on_update = on_update

        # Create output directories
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.reels_dir.mkdir(parents=True, exist_ok=True)

        # Statistics
        self.total_images = 0
        self.total_reels = 0
        self.total_highlights = 0
        self.skipped_images = 0
        self.skipped_reels = 0
        self.skipped_highlights = 0
        self.failed_downloads = 0
        self.start_time = None

        # Duplicate tracking
        self.downloaded_files: set = set()
        self._load_existing_files()
        self.log(f"📂 Saving to: {self.base_dir}")
        if self.downloaded_files:
            self.log(
                f"🗂️ Found {len(self.downloaded_files)} existing file(s) — new content only"
            )

    # ── Helpers ────────────────────────────────────────────────

    @staticmethod
    def _sanitize(name: str) -> str:
        """Remove characters invalid in filenames."""
        return re.sub(r'[<>:"/\\|?*]', "_", name).strip(". ")

    def _stopped(self) -> bool:
        if self.stop_flag is None:
            return False
        if callable(self.stop_flag):
            return bool(self.stop_flag())
        return bool(self.stop_flag.is_set())

    def _wait_backoff(self, seconds: float) -> bool:
        """Sleep during retry backoff, returning True immediately if stopped."""
        if self.stop_flag is not None and hasattr(self.stop_flag, "wait"):
            return bool(self.stop_flag.wait(timeout=seconds))
        end = time.time() + seconds
        while time.time() < end:
            if self._stopped():
                return True
            time.sleep(min(0.2, end - time.time()))
        return self._stopped()

    def _has_downloaded(self, filename: str) -> bool:
        return filename.casefold() in self.downloaded_files

    def _mark_downloaded(self, filename: str):
        self.downloaded_files.add(filename.casefold())

    def _load_existing_files(self):
        """Index already-downloaded filenames to skip duplicates."""
        for d in (self.images_dir, self.reels_dir):
            for f in d.iterdir():
                if f.is_file():
                    self._mark_downloaded(f.name)
        highlights_dir = self.base_dir / "highlights"
        if highlights_dir.exists():
            for f in highlights_dir.rglob("*"):
                if f.is_file():
                    self._mark_downloaded(f.name)

    # ── Timer ──────────────────────────────────────────────────

    def start_timer(self):
        self.start_time = time.time()

    def get_elapsed_time(self) -> str:
        if self.start_time is None:
            return "0s"
        elapsed = time.time() - self.start_time
        h = int(elapsed // 3600)
        m = int((elapsed % 3600) // 60)
        s = int(elapsed % 60)
        if h > 0:
            return f"{h}h {m}m {s}s"
        if m > 0:
            return f"{m}m {s}s"
        return f"{s}s"

    # ── Public download API ────────────────────────────────────

    def _notify_update(self):
        if self.on_update:
            try:
                self.on_update()
            except Exception:
                pass

    def _save_image_file(self, url: str, filepath: Path, filename: str, is_highlight: bool = False) -> bool:
        """Shared image download, avatar rejection, and WebP->JPEG conversion."""
        if self._has_downloaded(filename):
            if is_highlight:
                self.skipped_highlights += 1
            else:
                self.skipped_images += 1
            self.log(f"Skipping duplicate: {filename}")
            self._notify_update()
            return True

        filepath.parent.mkdir(parents=True, exist_ok=True)
        ok = self._download(url, filepath)
        if ok:
            # Safety net: reject small UI icons / default profile avatars (e.g. 224x224)
            dims = self._get_image_size(filepath)
            if dims is not None and dims[0] <= 250 and dims[1] <= 250:
                filepath.unlink(missing_ok=True)
                self.log(f"Skipping small icon/avatar ({dims[0]}x{dims[1]}): {filename}")
                return False

            # Convert WebP-disguised-as-jpg to real high-quality JPEG
            self._ensure_jpeg(filepath)
            if is_highlight:
                self.total_highlights += 1
            else:
                self.total_images += 1
            self._mark_downloaded(filename)
            label = "Highlight image saved" if is_highlight else "Image saved"
            self.log(f"{label}: {filename}")
            self._notify_update()
        elif not self._stopped():
            self.failed_downloads += 1
            self.log(f"Failed: {filename}")
        return ok

    def download_image(self, url: str, post_id: str, index: int = 0) -> bool:
        """Download a single post image with smart naming."""
        filename = f"{self.target_username}_img_{post_id}_{index + 1}.jpg"
        return self._save_image_file(url, self.images_dir / filename, filename, is_highlight=False)

    def _highlight_dir(self, highlight_id: str, title: str = "") -> Path:
        """Return sanitized per-highlight output folder under downloads/<user>/highlights/."""
        clean_title = self._sanitize(title)[:50].strip() if title else ""
        folder_name = f"{clean_title}_{highlight_id}" if clean_title else f"highlight_{highlight_id}"
        return self.base_dir / "highlights" / folder_name

    def download_highlight_image(
        self, url: str, highlight_id: str, index: int = 0, title: str = ""
    ) -> bool:
        """Download a highlight image slide into downloads/<user>/highlights/<title>_<id>/."""
        filename = f"{self.target_username}_hl_{highlight_id}_{index + 1}.jpg"
        target_dir = self._highlight_dir(highlight_id, title)
        return self._save_image_file(url, target_dir / filename, filename, is_highlight=True)

    def download_highlight_video(
        self, url: str, highlight_id: str, index: int = 0, title: str = ""
    ) -> bool:
        """Download a highlight video slide into downloads/<user>/highlights/<title>_<id>/."""
        filename = f"{self.target_username}_hl_{highlight_id}_{index + 1}.mp4"
        if self._has_downloaded(filename):
            self.skipped_highlights += 1
            self.log(f"Skipping duplicate highlight video: {filename}")
            self._notify_update()
            return True

        target_dir = self._highlight_dir(highlight_id, title)
        target_dir.mkdir(parents=True, exist_ok=True)
        filepath = target_dir / filename
        ok = self._download(url, filepath)
        if ok:
            if not self._has_video_track(filepath):
                filepath.unlink(missing_ok=True)
                self.log(f"Skipping audio-only stream (no video track): {filename}")
                return False
            self.total_highlights += 1
            self._mark_downloaded(filename)
            self.log(f"Highlight video saved: {filename}")
            self._notify_update()
        elif not self._stopped():
            self.failed_downloads += 1
            self.log(f"Failed highlight video: {filename}")
        return ok

    @staticmethod
    def _has_video_track(filepath: Path) -> bool:
        """Return True if an MP4 file contains a video track or codec box."""
        video_markers = (b"vide", b"avc1", b"hev1", b"hvc1", b"vp09", b"av01", b"mp4v")
        audio_markers = (b"soun", b"mp4a")
        try:
            size = filepath.stat().st_size
            with open(filepath, "rb") as f:
                if size <= 2 * 1024 * 1024:
                    sample = f.read()
                else:
                    head = f.read(512 * 1024)
                    f.seek(max(0, size - 512 * 1024))
                    sample = head + f.read(512 * 1024)
            if any(m in sample for m in video_markers):
                return True
            if any(m in sample for m in audio_markers):
                return False
            return True
        except Exception:
            return True

    @staticmethod
    def _get_image_size(filepath: Path):
        """Return (width, height) of an image file without holding a file lock."""
        try:
            with Image.open(filepath) as img:
                return img.size
        except Exception:
            return None

    def _ensure_jpeg(self, filepath: Path):
        """If the file is actually WebP (RIFF header), convert to real JPEG."""
        try:
            with open(filepath, "rb") as f:
                header = f.read(4)
            if header == b"RIFF":  # WebP signature
                img = Image.open(filepath)
                if img.mode in ("RGBA", "P", "LA", "PA"):
                    img = img.convert("RGB")
                img.save(str(filepath), "JPEG", quality=100, optimize=True)
                img.close()
                self.log(f"    Converted WebP -> JPEG (quality 95%)")
        except Exception as exc:
            self.log(f"    Format conversion note: {str(exc)[:80]}")

    def download_reel(self, url: str, post_id: str) -> bool:
        """Download a reel video."""
        filename = f"{self.target_username}_reel_{post_id}.mp4"
        if self._has_downloaded(filename):
            self.skipped_reels += 1
            self.log(f"Skipping duplicate reel: {filename}")
            self._notify_update()
            return True

        filepath = self.reels_dir / filename
        ok = self._download(url, filepath)
        if ok:
            if not self._has_video_track(filepath):
                filepath.unlink(missing_ok=True)
                self.log(f"Skipping audio-only stream (no video track): {filename}")
                return False
            self.total_reels += 1
            self._mark_downloaded(filename)
            self.log(f"Reel saved: {filename}")
            self._notify_update()
        elif not self._stopped():
            self.failed_downloads += 1
            self.log(f"Failed reel: {filename}")
        return ok

    # ── Core download with retry ───────────────────────────────

    def _download(self, url: str, filepath: Path, retries: int = 3) -> bool:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
                "Gecko/20100101 Firefox/128.0"
            ),
            "Referer": "https://www.instagram.com/",
            "Accept": "*/*",
        }

        for attempt in range(retries):
            if self._stopped():
                return False
            try:
                with requests.get(url, headers=headers, timeout=90, stream=True) as resp:
                    resp.raise_for_status()

                    with open(filepath, "wb") as fh:
                        for chunk in resp.iter_content(chunk_size=8192):
                            if self._stopped():
                                break
                            if chunk:
                                fh.write(chunk)

                if self._stopped():
                    filepath.unlink(missing_ok=True)
                    return False

                if filepath.exists() and filepath.stat().st_size > 0:
                    return True

                filepath.unlink(missing_ok=True)

            except requests.RequestException as exc:
                if self._stopped():
                    filepath.unlink(missing_ok=True)
                    return False
                wait = (2 ** attempt) * 2
                self.log(
                    f"Attempt {attempt + 1}/{retries} failed: "
                    f"{str(exc)[:80]}"
                )
                if attempt < retries - 1:
                    self.log(f"Retrying in {wait}s…")
                    if self._wait_backoff(wait):
                        return False
            except Exception as exc:
                if not self._stopped():
                    self.log(f"Unexpected error: {str(exc)[:80]}")
                break

        return False

    # ── Summary ────────────────────────────────────────────────

    def get_summary(self, total_posts: int = 0) -> str:
        elapsed = self.get_elapsed_time()
        status_text = "Completed Successfully" if self.failed_downloads == 0 else "Completed with Warnings"
        skipped_total = self.skipped_images + self.skipped_reels + self.skipped_highlights
        if total_posts == 0:
            total_posts = self.total_images + self.total_reels + self.failed_downloads
        skipped_line = f"Skipped (Exists) : {skipped_total}\n" if skipped_total > 0 else ""
        return (
            "\n"
            "----------------------------------------\n"
            "DOWNLOAD SUMMARY\n"
            "----------------------------------------\n"
            f"Status           : {status_text}\n"
            f"Target Profile   : {self.target_username}\n"
            f"Save Folder      : {self.base_dir}\n"
            f"Total Posts      : {total_posts}\n"
            f"Images Saved     : {self.total_images}\n"
            f"Reels Saved      : {self.total_reels}\n"
            f"Highlights Saved : {self.total_highlights}\n"
            f"{skipped_line}"
            f"Time Elapsed     : {elapsed}\n"
            f"Failed / Errors  : {self.failed_downloads}\n"
            "----------------------------------------"
        )
