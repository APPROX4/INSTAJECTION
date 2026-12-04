import os
import re
import sys
import time
import threading
import queue
import datetime
import webbrowser
from tkinter import END, filedialog

import customtkinter as ctk
from PIL import Image as PILImage, ImageDraw, ImageTk

from config import ConfigManager
from instagram_bot import InstagramBot


# ═══════════════════════════════════════════════════════════════
#  COLOUR PALETTE & DESIGN TOKENS
# ═══════════════════════════════════════════════════════════════

APP_VERSION          = "V : 2.0.2"
BG_MAIN              = "#0F0F11"     # Window background (behind the card)
BG_CARD              = "#131224"     # Main card / panel background
BG_INPUT             = "#24204D"     # Input boxes & log box
INPUT_BORDER         = "#352F72"     # Subtle input border
INPUT_BORDER_FOCUS   = "#756AE6"     # Active input focus ring
TEXT                 = "#F2F2F3"     # Primary text
TEXT_MUTED           = "#8B8B99"     # Placeholder / muted text

# Download order segmented pill
SEG_BG               = "#1A1738"
SEG_BORDER           = "#322C6B"
SEG_ACTIVE_BG        = "#4D43B2"
SEG_ACTIVE_HVR       = "#5B50C9"
SEG_ACTIVE_BORDER    = "#7D72EE"
SEG_IDLE_HVR         = "#262154"
SEG_IDLE_TXT         = "#8E90B2"

# Primary Start / Stop buttons
ACCENT_START         = "#4D43B2"     # Start button enabled
ACCENT_START_H       = "#5E53CC"     # Start button hover (elevated)
ACCENT_START_PRESS   = "#3C3394"     # Start button pressed
ACCENT_START_BORDER  = "#7B70EC"
ACCENT_START_DIS_BG  = "#221E48"
ACCENT_START_DIS_BDR = "#322D66"
ACCENT_START_DIS_TXT = "#6C6E90"

ACCENT_STOP          = "#B83B66"     # Stop button enabled
ACCENT_STOP_H        = "#D14776"     # Stop button hover (elevated)
ACCENT_STOP_PRESS    = "#912A4E"     # Stop button pressed
ACCENT_STOP_BORDER   = "#EA6D98"
ACCENT_STOP_DIS_BG   = "#311C34"
ACCENT_STOP_DIS_BDR  = "#4A2A4D"
ACCENT_STOP_DIS_TXT  = "#7B617E"

# Copy log button
COPY_BTN_BG          = "#252154"
COPY_BTN_HVR         = "#342E75"
COPY_BTN_PRESS       = "#1C1842"
COPY_BTN_BORDER      = "#48409C"
COPY_BTN_BORDER_HVR  = "#786EE6"
COPY_BTN_TXT         = "#DCE0F5"
COPY_BTN_OK_BG       = "#143D30"
COPY_BTN_OK_BORDER   = "#00E676"
COPY_BTN_OK_TXT      = "#69F0AE"
COPY_BTN_WARN_BG     = "#3A2D1D"
COPY_BTN_WARN_BORDER = "#FFD740"
COPY_BTN_WARN_TXT    = "#FFD740"

CHECKBOX_FG          = "#4D43B2"     # Checkbox fill colour
LOG_PANEL_BG         = "#171433"     # Console log body background
LOG_HEADER_BG        = "#211D47"     # Console header bar background
LOG_FG               = "#CBD5E1"     # Default log text colour
LOG_TS_FG            = "#5F6488"     # Muted timestamp colour
LOG_DIVIDER_FG       = "#393373"     # Summary divider colour
SUCCESS              = "#00E676"
ERROR                = "#FF5252"
WARNING              = "#FFD740"
EYE_COLOR            = "#9A9BC0"
EYE_COLOR_HOVER      = "#FFFFFF"
EYE_COLOR_ACTIVE     = "#C9C2FF"
CARD_OX = 52
CARD_OY = 4


# ═══════════════════════════════════════════════════════════════
#  APPLICATION
# ═══════════════════════════════════════════════════════════════

class InstajectionApp(ctk.CTk):
    """INSTAJECTION — Main application window."""

    WIDTH  = 820
    HEIGHT = 597

    def __init__(self):
        super().__init__()

        # ── Window ─────────────────────────────────────────────
        self.title("INSTAJECTION")
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.minsize(self.WIDTH, self.HEIGHT)
        self.maxsize(self.WIDTH, self.HEIGHT)
        self.configure(fg_color=BG_MAIN)
        self.resizable(False, False)

        # ── Window icon (taskbar / title bar) ─────────────────
        # CustomTkinter overrides the icon in its __init__, so
        # we must delay our icon setup to run after CTk finishes.
        self._icon_path = self._get_icon_path()
        if os.path.exists(self._icon_path):
            self.after(100, self._set_window_icon)

        # ── State ──────────────────────────────────────────────
        self.config_mgr = ConfigManager()
        self.log_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.bot_thread: threading.Thread | None = None
        self.active_bot: InstagramBot | None = None
        self.is_running = False
        self._copy_feedback_state = "idle"
        self._copy_reset_after_id = None
        self._progress_mode = "determinate"

        # ── Build crisp vector icons ───────────────────────────
        self._init_icons()

        # ── Build UI ───────────────────────────────────────────
        self._build_ui()

        # ── Load saved credentials ─────────────────────────────
        self._load_saved_creds()

        # ── Start log-queue poller ─────────────────────────────
        self._poll_log_queue()

        # ── Graceful close ─────────────────────────────────────
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ═══════════════════════════════════════════════════════════
    #  UI BUILDER
    # ═══════════════════════════════════════════════════════════

    def _p(self, wx, wy):
        return (wx + CARD_OX, wy + CARD_OY)

    # ── Crisp Supersampled Vector Icon Builders ────────────────

    @staticmethod
    def _cap_points(draw: ImageDraw.ImageDraw, points: list, width: int, color: str):
        """Draw round line caps at vertices for smooth vector strokes."""
        r = width / 2.0
        for px, py in points:
            draw.ellipse([px - r, py - r, px + r, py + r], fill=color)

    @staticmethod
    def _quad_bezier(p0, p1, p2, steps: int = 28) -> list:
        pts = []
        for i in range(steps + 1):
            t = i / steps
            mt = 1.0 - t
            x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
            y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
            pts.append((x, y))
        return pts

    def _stroke_smooth(self, draw: ImageDraw.ImageDraw, points: list, width: int, color: str):
        """Draw a smooth constant-width curve without polyline joint artifacts."""
        r = width / 2.0
        for px, py in points:
            draw.ellipse([px - r, py - r, px + r, py + r], fill=color)

    def _make_eye_icon(self, slashed: bool, color: str) -> ctk.CTkImage:
        """Render a crisp 18x18 open-eye or eye-off vector icon."""
        s = 72
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        stroke = 6

        top = self._quad_bezier((8, 36), (36, 4), (64, 36), steps=48)
        bot = self._quad_bezier((8, 36), (36, 68), (64, 36), steps=48)
        self._stroke_smooth(d, top, stroke, color)
        self._stroke_smooth(d, bot, stroke, color)

        # Crisp hollow iris circle
        d.ellipse([26, 26, 46, 46], outline=color, width=stroke)

        if slashed:
            slash_pts = [(13, 13), (59, 59)]
            d.line(slash_pts, fill=(0, 0, 0, 0), width=14)
            d.line(slash_pts, fill=color, width=stroke)
            self._cap_points(d, slash_pts, stroke, color)

        return ctk.CTkImage(light_image=img, dark_image=img, size=(18, 18))

    def _make_image_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 13x13 gallery/image vector icon."""
        s = 52
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([7, 9, 45, 43], radius=8, outline=color, width=5)
        d.ellipse([14, 15, 21, 22], fill=color)
        hills = [(10, 37), (21, 26), (30, 34), (36, 28), (42, 37)]
        d.line(hills, fill=color, width=5, joint="curve")
        self._cap_points(d, [hills[0], hills[-1]], 5, color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(13, 13))

    def _make_reel_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 13x13 video/reel play vector icon."""
        s = 52
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([7, 9, 45, 43], radius=8, outline=color, width=5)
        d.polygon([(22, 18), (22, 34), (36, 26)], fill=color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(13, 13))

    def _make_highlight_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 13x13 story-ring + sparkle highlight vector icon."""
        s = 52
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse([6, 6, 46, 46], outline=color, width=5)
        # 4-point sparkle centered at (26, 26)
        star = [
            (26, 15), (29, 23), (37, 26), (29, 29),
            (26, 37), (23, 29), (15, 26), (23, 23),
        ]
        d.polygon(star, fill=color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(13, 13))

    def _make_download_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 15x15 download-tray vector icon."""
        s = 60
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.line([(30, 9), (30, 34)], fill=color, width=5)
        self._cap_points(d, [(30, 9)], 5, color)
        chev = [(20, 24), (30, 35), (40, 24)]
        d.line(chev, fill=color, width=5, joint="curve")
        self._cap_points(d, [chev[0], chev[-1]], 5, color)
        tray = [(11, 39), (11, 48), (49, 48), (49, 39)]
        d.line(tray, fill=color, width=5, joint="curve")
        self._cap_points(d, tray, 5, color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(15, 15))

    def _make_stop_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 13x13 rounded stop-square icon."""
        s = 52
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([12, 12, 40, 40], radius=6, fill=color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(13, 13))

    def _make_copy_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 14x14 overlapping clipboard/copy icon."""
        s = 56
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([10, 10, 36, 36], radius=6, outline=color, width=5)
        d.rectangle([18, 18, 48, 48], fill=(0, 0, 0, 0))
        d.rounded_rectangle([20, 20, 46, 46], radius=6, outline=color, width=5)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(14, 14))

    def _make_check_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 14x14 checkmark icon."""
        s = 56
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        pts = [(12, 29), (24, 41), (44, 17)]
        d.line(pts, fill=color, width=6, joint="curve")
        self._cap_points(d, [pts[0], pts[-1]], 6, color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(14, 14))

    def _make_folder_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 15x15 vector folder icon."""
        s = 60
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # Solid rounded tab joined seamlessly onto the rounded folder body
        d.polygon([(8, 22), (8, 14), (11, 11), (24, 11), (31, 22)], fill=color)
        d.rounded_rectangle([7, 19, 53, 49], radius=7, outline=color, width=5)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(15, 15))

    def _make_reset_icon(self, color: str) -> ctk.CTkImage:
        """Render a crisp 10x10 close/reset X icon."""
        s = 40
        img = PILImage.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        steps = 20
        d1 = [(11 + 18 * i / steps, 11 + 18 * i / steps) for i in range(steps + 1)]
        d2 = [(29 - 18 * i / steps, 11 + 18 * i / steps) for i in range(steps + 1)]
        self._stroke_smooth(d, d1, 5, color)
        self._stroke_smooth(d, d2, 5, color)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(10, 10))

    def _init_icons(self):
        """Pre-render all UI vector icons once."""
        self._icon_eye_show = self._make_eye_icon(False, EYE_COLOR)
        self._icon_eye_show_hvr = self._make_eye_icon(False, EYE_COLOR_HOVER)
        self._icon_eye_hide = self._make_eye_icon(True, EYE_COLOR_ACTIVE)
        self._icon_eye_hide_hvr = self._make_eye_icon(True, EYE_COLOR_HOVER)

        self._icon_img_active = self._make_image_icon("#FFFFFF")
        self._icon_img_idle = self._make_image_icon(SEG_IDLE_TXT)
        self._icon_reel_active = self._make_reel_icon("#FFFFFF")
        self._icon_reel_idle = self._make_reel_icon(SEG_IDLE_TXT)
        self._icon_hl_active = self._make_highlight_icon("#FFFFFF")
        self._icon_hl_idle = self._make_highlight_icon(SEG_IDLE_TXT)

        self._icon_dl_active = self._make_download_icon("#FFFFFF")
        self._icon_dl_disabled = self._make_download_icon(ACCENT_START_DIS_TXT)
        self._icon_stop_active = self._make_stop_icon("#FFFFFF")
        self._icon_stop_disabled = self._make_stop_icon(ACCENT_STOP_DIS_TXT)

        self._icon_copy_idle = self._make_copy_icon(COPY_BTN_TXT)
        self._icon_copy_hvr = self._make_copy_icon("#FFFFFF")
        self._icon_copy_ok = self._make_check_icon(COPY_BTN_OK_TXT)

        self._icon_folder_default = self._make_folder_icon("#8B92B8")
        self._icon_folder_custom = self._make_folder_icon("#7DD3FC")
        self._icon_folder_btn = self._make_folder_icon("#FFFFFF")
        self._icon_reset_x = self._make_reset_icon("#C5CBE6")

    @staticmethod
    def _bind_focus_ring(entry: ctk.CTkEntry, target_widget):
        """Highlight an input container border smoothly when focused."""
        entry.bind(
            "<FocusIn>",
            lambda e: target_widget.configure(border_color=INPUT_BORDER_FOCUS),
        )
        entry.bind(
            "<FocusOut>",
            lambda e: target_widget.configure(border_color=INPUT_BORDER),
        )

    def _set_window_icon(self):
        """Set the window/taskbar icon from bundled official icon assets."""
        try:
            if sys.platform == "win32":
                try:
                    import ctypes
                    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                        f"APPROX.Instajection.{APP_VERSION}"
                    )
                except Exception:
                    pass

            ico_file = self._resolve_logo_asset("icon.ico")
            if os.path.isfile(ico_file):
                self.iconbitmap(ico_file)
            elif os.path.isfile(self._icon_path):
                import tempfile
                with PILImage.open(self._icon_path) as raw_img:
                    icon_img = raw_img.convert("RGBA")
                    if max(icon_img.size) < 256:
                        icon_img = icon_img.resize((256, 256), PILImage.Resampling.LANCZOS)
                    ico_path = os.path.join(tempfile.gettempdir(), "instajection_icon.ico")
                    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
                    icon_img.save(ico_path, format="ICO", sizes=sizes)
                self.iconbitmap(ico_path)

            if os.path.isfile(self._icon_path):
                with PILImage.open(self._icon_path) as icon_img:
                    self._icon_photo = ImageTk.PhotoImage(
                        icon_img.resize((32, 32), PILImage.Resampling.LANCZOS)
                    )
                self.iconphoto(True, self._icon_photo)
        except Exception:
            pass

    def _resolve_logo_asset(self, filename: str) -> str:
        """Resolve an asset under logo/ across dev, PyInstaller, and portable launches."""
        candidates = []
        is_packaged_exe = getattr(sys, "frozen", False) or (
            os.path.basename(sys.executable).lower().startswith("instajection")
        )

        if is_packaged_exe:
            base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            candidates.extend([
                os.path.join(base, "logo", filename),
                os.path.join(base, filename),
                os.path.join(exe_dir, "logo", filename),
            ])

        curr_dir = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(curr_dir, "logo", filename))
        candidates.append(os.path.join(os.path.dirname(curr_dir), "logo", filename))

        if sys.argv:
            main_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
            candidates.append(os.path.join(main_dir, "logo", filename))

        candidates.append(os.path.join(os.getcwd(), "logo", filename))

        for path in candidates:
            if os.path.isfile(path):
                return path

        return os.path.join(curr_dir, "logo", filename)

    def _get_logo_path(self):
        """Resolve banner logo path (instajection.png)."""
        return self._resolve_logo_asset("instajection.png")

    def _get_icon_path(self):
        """Resolve program icon path (instajection-icon.png) for window/taskbar icon."""
        return self._resolve_logo_asset("instajection-icon.png")

    def _build_ui(self):
        # ── Background card ────────────────────────────────────
        # Oversized frame at (-52,-4) so its edges sit outside the
        # window and the rounded corners frame the visible area.
        # ALL widgets are children of this frame so that
        # fg_color="transparent" inherits #131224 — no dark bars.
        self.bg_card = ctk.CTkFrame(
            self, fg_color=BG_CARD, border_width=0,
            corner_radius=23, width=960, height=613,
        )
        self.bg_card.place(x=-52, y=-4)
        c = self.bg_card   # shorthand — every widget goes here

        # ────────────────────────────────────────────────────────
        #  LOGO
        # ────────────────────────────────────────────────────────
        logo_path = self._get_logo_path()
        if os.path.exists(logo_path):
            logo_img = PILImage.open(logo_path)
            aspect = logo_img.width / logo_img.height
            logo_h = 120
            logo_w = int(aspect * logo_h)
            self.logo_ctk = ctk.CTkImage(
                light_image=logo_img, dark_image=logo_img,
                size=(logo_w, logo_h),
            )
            # Center logo in the middle of the window
            logo_wx = (self.WIDTH - logo_w) // 2
            x, y = self._p(logo_wx, 10)
            self.logo_label = ctk.CTkLabel(
                c, image=self.logo_ctk, text="",
                fg_color="transparent",
            )
            self.logo_label.place(x=x, y=y)

        # ────────────────────────────────────────────────────────
        #  USERNAME / EMAIL
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 104)
        ctk.CTkLabel(
            c, text="USERNAME / EMAIL",
            text_color=TEXT, fg_color="transparent",
            font=("Verdana", 13), anchor="w",
            width=212, height=22, justify="left",
        ).place(x=x, y=y)

        x, y = self._p(36, 128)
        self.username_entry = ctk.CTkEntry(
            c, fg_color=BG_INPUT, border_color=INPUT_BORDER,
            text_color="#FFFFFF", corner_radius=8,
            font=("Arial", 14), width=332, height=36,
            border_width=1, placeholder_text_color=TEXT_MUTED,
        )
        self.username_entry.place(x=x, y=y)
        self.username_entry.bind("<KeyRelease>", lambda e: self._validate())
        self._bind_focus_ring(self.username_entry, self.username_entry)

        # ────────────────────────────────────────────────────────
        #  PASSWORD
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 172)
        ctk.CTkLabel(
            c, text="PASSWORD",
            text_color=TEXT, fg_color="transparent",
            font=("Verdana", 13), anchor="w",
            width=212, height=22, justify="left",
        ).place(x=x, y=y)

        x, y = self._p(36, 196)
        self.password_frame = ctk.CTkFrame(
            c, fg_color=BG_INPUT, border_color=INPUT_BORDER,
            corner_radius=8, width=332, height=36, border_width=1,
        )
        self.password_frame.place(x=x, y=y)
        self.password_frame.pack_propagate(False)

        self.password_entry = ctk.CTkEntry(
            self.password_frame, show="●",
            fg_color="transparent", border_width=0, corner_radius=0,
            text_color="#FFFFFF", font=("Arial", 14),
            placeholder_text_color=TEXT_MUTED,
        )
        self.password_entry.pack(
            side="left", fill="both", expand=True, padx=(8, 2), pady=2
        )
        self.password_entry.bind("<KeyRelease>", lambda e: self._validate())
        self._bind_focus_ring(self.password_entry, self.password_frame)

        # Seamless vector Eye toggle inside password container
        self.show_pass_var = ctk.BooleanVar(value=False)
        self.eye_btn = ctk.CTkButton(
            self.password_frame, text="",
            image=self._icon_eye_show,
            width=30, height=26,
            fg_color="transparent",
            hover_color="#342E72",
            command=self._toggle_password_visibility,
            corner_radius=6,
            cursor="hand2",
        )
        self.eye_btn.pack(side="right", padx=(0, 5))
        self.eye_btn.bind("<Enter>", lambda e: self._update_eye_icon(hovered=True))
        self.eye_btn.bind("<Leave>", lambda e: self._update_eye_icon(hovered=False))

        # ────────────────────────────────────────────────────────
        #  REMEMBER CHECKBOX
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 238)
        self.remember_var = ctk.BooleanVar(value=False)
        self.remember_cb = ctk.CTkCheckBox(
            c, text="REMEMBER",
            variable=self.remember_var,
            fg_color=CHECKBOX_FG,
            hover_color="#5E53CC",
            border_color="#5349B8",
            border_width=2,
            text_color=TEXT,
            font=("Arial", 13),
            width=140, height=26,
            corner_radius=5,
            checkbox_height=18, checkbox_width=18,
            checkmark_color="#FFFFFF",
            cursor="hand2",
        )
        self.remember_cb.place(x=x, y=y)

        # ────────────────────────────────────────────────────────
        #  TARGET USERNAME / URL
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 272)
        ctk.CTkLabel(
            c, text="TARGET USERNAME / URL",
            text_color=TEXT, fg_color="transparent",
            font=("Verdana", 13), anchor="w",
            width=212, height=22, justify="left",
        ).place(x=x, y=y)

        x, y = self._p(36, 296)
        self.target_entry = ctk.CTkEntry(
            c, fg_color=BG_INPUT, border_color=INPUT_BORDER,
            text_color="#FFFFFF", corner_radius=8,
            font=("Arial", 14), width=332, height=36,
            border_width=1, placeholder_text_color=TEXT_MUTED,
        )
        self.target_entry.place(x=x, y=y)
        self.target_entry.bind("<KeyRelease>", lambda e: self._validate())
        self._bind_focus_ring(self.target_entry, self.target_entry)

        # ────────────────────────────────────────────────────────
        #  DOWNLOAD LOCATION (Default or Previously Saved Folder)
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 340)
        ctk.CTkLabel(
            c, text="DOWNLOAD LOCATION",
            text_color=TEXT, fg_color="transparent",
            font=("Verdana", 13), anchor="w",
            width=300, height=22, justify="left",
        ).place(x=x, y=y)

        self.download_dir_var = ctk.StringVar(
            value=self.config_mgr.get_download_dir()
        )
        x, y = self._p(36, 364)
        self.location_frame = ctk.CTkFrame(
            c, fg_color=BG_INPUT, border_color=INPUT_BORDER,
            corner_radius=8, width=332, height=36, border_width=1,
        )
        self.location_frame.place(x=x, y=y)
        self.location_frame.pack_propagate(False)

        self.location_icon_lbl = ctk.CTkLabel(
            self.location_frame, text="",
            image=self._icon_folder_default,
            fg_color="transparent", width=18,
            cursor="hand2",
        )
        self.location_icon_lbl.pack(side="left", padx=(10, 6))
        self.location_icon_lbl.bind("<Button-1>", lambda e: self._browse_download_dir())

        self.location_label = ctk.CTkLabel(
            self.location_frame, text="Default (./downloads)",
            text_color="#9AA2C8", fg_color="transparent",
            font=("Segoe UI", 11), anchor="w",
            cursor="hand2",
        )
        self.location_label.pack(side="left", fill="x", expand=True)
        self.location_label.bind("<Button-1>", lambda e: self._browse_download_dir())

        self.browse_btn = ctk.CTkButton(
            self.location_frame, text="FOLDER",
            image=self._icon_folder_btn, compound="left",
            fg_color="#3E3596", hover_color="#5347BD",
            border_color="#6E62DF", border_width=1,
            text_color="#FFFFFF", corner_radius=6,
            font=("Segoe UI", 10, "bold"),
            width=76, height=26,
            cursor="hand2",
            command=self._browse_download_dir,
        )
        self.browse_btn.pack(side="right", padx=(4, 5), pady=5)

        self.location_reset_btn = ctk.CTkButton(
            self.location_frame, text="",
            image=self._icon_reset_x,
            fg_color="#2D2763", hover_color="#473E94",
            border_color="#4B42A3", border_width=1,
            corner_radius=6, width=24, height=24,
            cursor="hand2",
            command=self._reset_download_dir,
        )
        self._sync_location_ui()

        # Hover polish on location container
        for w in (self.location_frame, self.location_icon_lbl, self.location_label):
            w.bind("<Enter>", lambda e: self.location_frame.configure(border_color="#5349B8"))
            w.bind("<Leave>", lambda e: self.location_frame.configure(border_color=INPUT_BORDER))

        # ────────────────────────────────────────────────────────
        #  DOWNLOAD PRIORITY (FIRST): IMAGES / REELS / HIGHLIGHT
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 408)
        ctk.CTkLabel(
            c, text="DOWNLOAD PRIORITY (FIRST)",
            text_color=TEXT, fg_color="transparent",
            font=("Verdana", 13), anchor="w",
            width=300, height=22, justify="left",
        ).place(x=x, y=y)

        self.order_var = ctk.StringVar(
            value=self.config_mgr.get_download_order()
        )
        x, y = self._p(36, 432)
        self.order_container = ctk.CTkFrame(
            c, fg_color=SEG_BG, border_color=SEG_BORDER,
            border_width=1, corner_radius=10,
            width=332, height=38,
        )
        self.order_container.place(x=x, y=y)
        self.order_container.pack_propagate(False)

        self.images_first_btn = ctk.CTkButton(
            self.order_container, text="IMAGES",
            image=self._icon_img_active, compound="left",
            font=("Segoe UI", 10, "bold"),
            corner_radius=7, border_width=1,
            width=102, height=30,
            cursor="hand2",
            command=lambda: self._set_download_order("images_first"),
        )
        self.images_first_btn.pack(side="left", fill="y", padx=(4, 2), pady=4)

        self.reels_first_btn = ctk.CTkButton(
            self.order_container, text="REELS",
            image=self._icon_reel_idle, compound="left",
            font=("Segoe UI", 10, "bold"),
            corner_radius=7, border_width=1,
            width=90, height=30,
            cursor="hand2",
            command=lambda: self._set_download_order("reels_first"),
        )
        self.reels_first_btn.pack(side="left", fill="y", padx=2, pady=4)

        self.highlights_first_btn = ctk.CTkButton(
            self.order_container, text="HIGHLIGHT",
            image=self._icon_hl_idle, compound="left",
            font=("Segoe UI", 10, "bold"),
            corner_radius=7, border_width=1,
            width=126, height=30,
            cursor="hand2",
            command=lambda: self._set_download_order("highlights_first"),
        )
        self.highlights_first_btn.pack(side="left", fill="y", padx=(2, 4), pady=4)
        self._sync_order_toggle_ui()

        # ────────────────────────────────────────────────────────
        #  START DOWNLOAD  &  STOP BUTTONS
        # ────────────────────────────────────────────────────────
        self._start_btn_pos = self._p(36, 480)
        self.start_btn = ctk.CTkButton(
            c, text="START DOWNLOAD",
            image=self._icon_dl_disabled, compound="left",
            fg_color=ACCENT_START_DIS_BG, hover_color=ACCENT_START_H,
            border_color=ACCENT_START_DIS_BDR, border_width=1,
            text_color=ACCENT_START_DIS_TXT,
            text_color_disabled=ACCENT_START_DIS_TXT,
            corner_radius=10,
            font=("Segoe UI", 12, "bold"),
            command=self._on_start, state="disabled",
            width=234, height=40,
            cursor="arrow",
        )
        self.start_btn.place(x=self._start_btn_pos[0], y=self._start_btn_pos[1])
        self._bind_tactile_button(
            self.start_btn, self._start_btn_pos[1],
            press_fg=ACCENT_START_PRESS,
            release_fg=lambda: ACCENT_START if self.start_btn.cget("state") == "normal" else ACCENT_START_DIS_BG,
        )

        self._stop_btn_pos = self._p(278, 480)
        self.stop_btn = ctk.CTkButton(
            c, text="STOP",
            image=self._icon_stop_disabled, compound="left",
            fg_color=ACCENT_STOP_DIS_BG, hover_color=ACCENT_STOP_H,
            border_color=ACCENT_STOP_DIS_BDR, border_width=1,
            text_color=ACCENT_STOP_DIS_TXT,
            text_color_disabled=ACCENT_STOP_DIS_TXT,
            corner_radius=10,
            font=("Segoe UI", 12, "bold"),
            command=self._on_stop, state="disabled",
            width=90, height=40,
            cursor="arrow",
        )
        self.stop_btn.place(x=self._stop_btn_pos[0], y=self._stop_btn_pos[1])
        self._bind_tactile_button(
            self.stop_btn, self._stop_btn_pos[1],
            press_fg=ACCENT_STOP_PRESS,
            release_fg=lambda: ACCENT_STOP if self.stop_btn.cget("state") == "normal" else ACCENT_STOP_DIS_BG,
        )

        # ────────────────────────────────────────────────────────
        #  ACTIVITY LOG CONSOLE (header + progress bar + rich log)
        # ────────────────────────────────────────────────────────
        x, y = self._p(392, 92)
        self.log_frame = ctk.CTkFrame(
            c, fg_color=LOG_PANEL_BG, border_color=SEG_BORDER,
            border_width=1, corner_radius=14,
            width=392, height=418,
        )
        self.log_frame.place(x=x, y=y)
        self.log_frame.pack_propagate(False)

        self.log_header = ctk.CTkFrame(
            self.log_frame, fg_color=LOG_HEADER_BG,
            corner_radius=10, height=38,
        )
        self.log_header.pack(fill="x", padx=5, pady=(5, 0))
        self.log_header.pack_propagate(False)

        self.status_dot = ctk.CTkLabel(
            self.log_header, text="●",
            text_color="#6E7194", fg_color="transparent",
            font=("Segoe UI", 12), width=16,
        )
        self.status_dot.pack(side="left", padx=(8, 3))

        self.phase_badge = ctk.CTkLabel(
            self.log_header, text="READY",
            fg_color="#2A255C", text_color="#C5CBE6",
            corner_radius=7, font=("Segoe UI", 10, "bold"),
            width=82, height=24,
        )
        self.phase_badge.pack(side="left", padx=(0, 6), pady=7)

        self.stats_bar = ctk.CTkFrame(
            self.log_header, fg_color="transparent",
        )
        self.stats_bar.pack(side="right", padx=(0, 8), pady=7)

        self.hl_stat_lbl = ctk.CTkLabel(
            self.stats_bar, text="HL 0",
            fg_color="#332618", text_color="#FCD34D",
            corner_radius=6, font=("Consolas", 11, "bold"),
            height=24, padx=7,
        )
        self.hl_stat_lbl.pack(side="right", padx=(4, 0))

        self.reel_stat_lbl = ctk.CTkLabel(
            self.stats_bar, text="REEL 0",
            fg_color="#381A35", text_color="#F9A8D4",
            corner_radius=6, font=("Consolas", 11, "bold"),
            height=24, padx=7,
        )
        self.reel_stat_lbl.pack(side="right", padx=(4, 0))

        self.img_stat_lbl = ctk.CTkLabel(
            self.stats_bar, text="IMG 0",
            fg_color="#212358", text_color="#93C5FD",
            corner_radius=6, font=("Consolas", 11, "bold"),
            height=24, padx=7,
        )
        self.img_stat_lbl.pack(side="right")

        self.progress_bar = ctk.CTkProgressBar(
            self.log_frame, height=5, corner_radius=2,
            fg_color="#120F28", progress_color="#756AE6",
            mode="determinate", indeterminate_speed=0.75,
        )
        self.progress_bar.pack(fill="x", padx=7, pady=(5, 2))
        self.progress_bar.set(0.0)

        self.log_box = ctk.CTkTextbox(
            self.log_frame, fg_color=LOG_PANEL_BG, text_color=LOG_FG,
            font=("Consolas", 10),
            corner_radius=10, border_width=0,
            wrap="word", state="disabled",
            scrollbar_button_color="#2E2960",
            scrollbar_button_hover_color="#48409C",
        )
        self.log_box.pack(fill="both", expand=True, padx=4, pady=(2, 5))

        # ────────────────────────────────────────────────────────
        #  FOOTER — APPROX
        # ────────────────────────────────────────────────────────
        x, y = self._p(36, 558)
        self.approx_label = ctk.CTkLabel(
            c, text="APPROX",
            text_color="#64B5F6", fg_color="transparent",
            font=("Verdana", 12, "bold"), anchor="w",
            cursor="hand2",
        )
        self.approx_label.place(x=x, y=y)
        self.approx_label.bind("<Button-1>", self._open_github)
        self.approx_label.bind("<Enter>", lambda e: self.approx_label.configure(text_color="#90CAF9"))
        self.approx_label.bind("<Leave>", lambda e: self.approx_label.configure(text_color="#64B5F6"))

        x, y = self._p(694, 558)
        self.status_label = ctk.CTkLabel(
            c, text=APP_VERSION,
            text_color=TEXT_MUTED, fg_color="transparent",
            font=("Verdana", 12), anchor="e",
            width=90, justify="right",
        )
        self.status_label.place(x=x, y=y)

        # ────────────────────────────────────────────────────────
        #  CLEAR & COPY LOG BUTTONS
        # ────────────────────────────────────────────────────────
        cx, cy = self._p(572, 519)
        self.clear_btn = ctk.CTkButton(
            c, text="CLEAR",
            fg_color="#1E1B42", hover_color="#2B265E",
            border_color=INPUT_BORDER, border_width=1,
            text_color="#9AA2C8", corner_radius=8,
            font=("Segoe UI", 10, "bold"),
            command=self._clear_logs,
            width=80, height=30,
            cursor="hand2",
        )
        self.clear_btn.place(x=cx, y=cy)

        self._copy_btn_pos = self._p(660, 519)
        self.copy_btn = ctk.CTkButton(
            c, text="COPY LOG",
            image=self._icon_copy_idle, compound="left",
            fg_color=COPY_BTN_BG, hover_color=COPY_BTN_HVR,
            border_color=COPY_BTN_BORDER, border_width=1,
            text_color=COPY_BTN_TXT, corner_radius=8,
            font=("Segoe UI", 11, "bold"),
            command=self._copy_logs,
            width=124, height=30,
            cursor="hand2",
        )
        self.copy_btn.place(x=self._copy_btn_pos[0], y=self._copy_btn_pos[1])
        self.copy_btn.bind("<Enter>", self._on_copy_enter)
        self.copy_btn.bind("<Leave>", self._on_copy_leave)
        self.copy_btn.bind("<ButtonPress-1>", self._on_copy_press)
        self.copy_btn.bind("<ButtonRelease-1>", self._on_copy_release)

    # ═══════════════════════════════════════════════════════════
    #  ACTIONS & LOGIC
    # ═══════════════════════════════════════════════════════════

    def _open_github(self, event=None):
        """Open author GitHub repository in default browser."""
        webbrowser.open_new_tab(
            "https://github.com/APPROX4/Instagram-Profile-Downloader-Script"
        )

    def _bind_tactile_button(self, btn: ctk.CTkButton, base_y: int, press_fg: str, release_fg):
        """Add subtle 1px physical press/release feedback on enabled CTkButtons."""
        def on_press(_event=None):
            if btn.cget("state") == "normal":
                btn.place_configure(y=base_y + 1)
                btn.configure(fg_color=press_fg)

        def on_release(_event=None):
            btn.place_configure(y=base_y)
            btn.configure(fg_color=release_fg())

        btn.bind("<ButtonPress-1>", on_press)
        btn.bind("<ButtonRelease-1>", on_release)

    def _validate(self):
        """Enable Start only when all required fields are filled."""
        u = self.username_entry.get().strip()
        p = self.password_entry.get().strip()
        t = self.target_entry.get().strip()
        can_start = bool(u and p and t) and not self.is_running
        self._sync_action_buttons(can_start=can_start)

    def _sync_action_buttons(self, can_start: bool | None = None):
        """Update Start and Stop button styles, icons, borders, and cursors."""
        if can_start is None:
            u = self.username_entry.get().strip()
            p = self.password_entry.get().strip()
            t = self.target_entry.get().strip()
            can_start = bool(u and p and t) and not self.is_running

        if can_start:
            self.start_btn.configure(
                state="normal",
                fg_color=ACCENT_START,
                hover_color=ACCENT_START_H,
                border_color=ACCENT_START_BORDER,
                text_color="#FFFFFF",
                image=self._icon_dl_active,
                cursor="hand2",
            )
        else:
            self.start_btn.configure(
                state="disabled",
                fg_color=ACCENT_START_DIS_BG,
                hover_color=ACCENT_START_DIS_BG,
                border_color=ACCENT_START_DIS_BDR,
                text_color=ACCENT_START_DIS_TXT,
                image=self._icon_dl_disabled,
                cursor="arrow",
            )

        if self.is_running:
            self.stop_btn.configure(
                state="normal",
                fg_color=ACCENT_STOP,
                hover_color=ACCENT_STOP_H,
                border_color=ACCENT_STOP_BORDER,
                text_color="#FFFFFF",
                image=self._icon_stop_active,
                cursor="hand2",
            )
        else:
            self.stop_btn.configure(
                state="disabled",
                fg_color=ACCENT_STOP_DIS_BG,
                hover_color=ACCENT_STOP_DIS_BG,
                border_color=ACCENT_STOP_DIS_BDR,
                text_color=ACCENT_STOP_DIS_TXT,
                image=self._icon_stop_disabled,
                cursor="arrow",
            )

    def _update_eye_icon(self, hovered: bool = False):
        """Keep password eye icon synchronized with visibility and hover state."""
        is_shown = self.show_pass_var.get()
        if is_shown:
            icon = self._icon_eye_hide_hvr if hovered else self._icon_eye_hide
        else:
            icon = self._icon_eye_show_hvr if hovered else self._icon_eye_show
        self.eye_btn.configure(image=icon)

    def _toggle_password_visibility(self):
        is_shown = not self.show_pass_var.get()
        self.show_pass_var.set(is_shown)
        self.password_entry.configure(show="" if is_shown else "●")
        self._update_eye_icon(hovered=True)

    def _set_download_order(self, order: str):
        """Switch priority between images_first, reels_first, or highlights_first."""
        if order not in ("images_first", "reels_first", "highlights_first"):
            return
        self.order_var.set(order)
        self.config_mgr.set_download_order(order)
        self._sync_order_toggle_ui()

    def _sync_order_toggle_ui(self):
        """Style active vs inactive priority pill segments uniformly."""
        current = self.order_var.get()
        segments = (
            ("images_first", self.images_first_btn, self._icon_img_active, self._icon_img_idle),
            ("reels_first", self.reels_first_btn, self._icon_reel_active, self._icon_reel_idle),
            ("highlights_first", self.highlights_first_btn, self._icon_hl_active, self._icon_hl_idle),
        )
        for key, btn, active_icon, idle_icon in segments:
            if key == current:
                btn.configure(
                    fg_color=SEG_ACTIVE_BG,
                    hover_color=SEG_ACTIVE_HVR,
                    border_width=1,
                    border_color=SEG_ACTIVE_BORDER,
                    text_color="#FFFFFF",
                    image=active_icon,
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=SEG_IDLE_HVR,
                    border_width=0,
                    border_color=SEG_BG,
                    text_color=SEG_IDLE_TXT,
                    image=idle_icon,
                )

    @staticmethod
    def _default_base_dir() -> str:
        """Return writable directory next to the executable or script."""
        if getattr(sys, "frozen", False) or os.path.basename(sys.executable).lower().startswith("instajection"):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(__file__))

    @staticmethod
    def _format_location_display(path: str, max_len: int = 24) -> str:
        """Shorten long paths while keeping drive/root and leaf folder readable."""
        if len(path) <= max_len:
            return path
        norm = os.path.normpath(path)
        drive, tail = os.path.splitdrive(norm)
        leaf = os.path.basename(norm)
        prefix = f"{drive}{os.sep}" if drive else ""
        if leaf and len(prefix) + len(leaf) + 4 <= max_len:
            return f"{prefix}…{os.sep}{leaf}"
        return f"…{norm[-(max_len - 1):]}"

    def _sync_location_ui(self):
        """Update folder icon, path text, and reset button visibility."""
        custom = self.download_dir_var.get().strip()
        if custom and os.path.isdir(custom):
            self.location_icon_lbl.configure(image=self._icon_folder_custom)
            self.location_label.configure(
                text=self._format_location_display(custom),
                text_color="#F2F2F3",
            )
            if not self.location_reset_btn.winfo_manager():
                self.location_reset_btn.pack(
                    side="right", padx=(4, 0), pady=6, after=self.browse_btn
                )
        else:
            if custom:
                self.download_dir_var.set("")
                self.config_mgr.set_download_dir("")
            self.location_icon_lbl.configure(image=self._icon_folder_default)
            self.location_label.configure(
                text="Default  ·  ./downloads",
                text_color="#9AA2C8",
            )
            if self.location_reset_btn.winfo_manager():
                self.location_reset_btn.pack_forget()

    def _browse_download_dir(self):
        """Open native directory chooser and persist selected location."""
        if self.is_running:
            return
        current = self.download_dir_var.get().strip()
        default_dl = os.path.join(self._default_base_dir(), "downloads")
        initial = (
            current if current and os.path.isdir(current)
            else (default_dl if os.path.isdir(default_dl) else self._default_base_dir())
        )
        chosen = filedialog.askdirectory(
            parent=self,
            title="Select Download Location",
            initialdir=initial,
        )
        if chosen:
            chosen = os.path.normpath(chosen)
            self.download_dir_var.set(chosen)
            self.config_mgr.set_download_dir(chosen)
            self._sync_location_ui()
            self._log_ui_event(f"Download folder: {chosen}", "info")

    def _reset_download_dir(self):
        """Reset download location back to default ./downloads."""
        if self.is_running:
            return
        self.download_dir_var.set("")
        self.config_mgr.set_download_dir("")
        self._sync_location_ui()
        self._log_ui_event("Download folder reset to default.", "muted")

    def _load_saved_creds(self):
        u, p = self.config_mgr.load_credentials()
        if u and p:
            self.username_entry.insert(0, u)
            self.password_entry.insert(0, p)
            self.remember_var.set(True)
            self._init_log_state()
            self._log_ui_event("Saved credentials loaded", "success")
        saved_dir = self.download_dir_var.get().strip()
        if saved_dir:
            self._init_log_state()
            self._log_ui_event(f"Using saved folder: {saved_dir}", "info")
        self._validate()

    # ── Start / Stop ───────────────────────────────────────────

    def _on_start(self):
        if self.is_running:
            return

        username = self.username_entry.get().strip()
        password = self.password_entry.get().strip()
        target   = self.target_entry.get().strip()

        if not (username and password and target):
            self._append_log("⚠️  Fill in all fields before starting.")
            return

        # Save or clear credentials
        if self.remember_var.get():
            self.config_mgr.save_credentials(username, password)
        else:
            self.config_mgr.clear_credentials()

        # Save download order & location
        self.config_mgr.set_download_order(self.order_var.get())
        self.config_mgr.set_download_dir(self.download_dir_var.get())

        # UI state
        self.is_running = True
        self.stop_event.clear()
        self._sync_action_buttons(can_start=False)
        self.browse_btn.configure(state="disabled", cursor="arrow")
        self.location_reset_btn.configure(state="disabled", cursor="arrow")
        self.status_label.configure(text=APP_VERSION, text_color=TEXT_MUTED)
        self._apply_progress("STARTING", None, {"images": 0, "reels": 0, "highlights": 0})
        self._log_ui_event("Starting download process…", "info")

        # Launch bot in background thread
        self.bot_thread = threading.Thread(
            target=self._bot_worker,
            args=(
                username,
                password,
                target,
                self.order_var.get(),
                self.download_dir_var.get().strip(),
            ),
            daemon=True,
        )
        self.bot_thread.start()

    def _on_stop(self):
        if not self.is_running:
            return

        self._init_log_state()
        self._apply_progress("STOPPING", None, None)
        self._log_ui_event("Stopping — closing browser…", "warning")
        self.stop_event.set()
        self.stop_btn.configure(
            state="disabled",
            fg_color=ACCENT_STOP_DIS_BG,
            hover_color=ACCENT_STOP_DIS_BG,
            border_color=ACCENT_STOP_DIS_BDR,
            text_color=ACCENT_STOP_DIS_TXT,
            image=self._icon_stop_disabled,
            cursor="arrow",
        )
        self.status_label.configure(text=APP_VERSION, text_color=TEXT_MUTED)

        # Give the worker 0.8s to exit cleanly on its own before forcing driver teardown
        def _stop_watcher():
            th = self.bot_thread
            if th and th.is_alive():
                th.join(timeout=0.8)
            bot = self.active_bot
            if bot is not None:
                bot.force_stop()

        threading.Thread(target=_stop_watcher, daemon=True).start()

    def _bot_worker(self, username, password, target, order, custom_dir=""):
        """Runs in a daemon thread – drives the InstagramBot."""
        base_dir = self._default_base_dir()
        bot = InstagramBot(
            log_callback=self._thread_safe_log,
            stop_flag=self.stop_event,
            progress_callback=self._thread_safe_progress,
        )
        self.active_bot = bot
        try:
            bot.run(
                username=username,
                password=password,
                target=target,
                download_order=order,
                base_dir=base_dir,
                custom_download_dir=custom_dir,
            )
        except Exception as exc:
            if not self.stop_event.is_set():
                self._thread_safe_log(f"❌ Unhandled: {exc}")
        finally:
            self.active_bot = None
            self.log_queue.put(("__DONE__", ""))

    def _thread_safe_log(self, message: str):
        """Push a log message from the worker thread to the queue."""
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_queue.put(("LOG", f"[{ts}]  {message}"))

    def _thread_safe_progress(self, phase: str, fraction, stats):
        """Push live phase/progress updates from worker thread to UI."""
        self.log_queue.put(("PROGRESS", (phase, fraction, stats)))

    # ── Log queue consumer ─────────────────────────────────────

    def _poll_log_queue(self):
        """Process queued log and progress events on the main thread."""
        try:
            while True:
                kind, payload = self.log_queue.get_nowait()
                if kind == "__DONE__":
                    self._on_bot_done()
                elif kind == "LOG":
                    self._smart_log(payload)
                elif kind == "PROGRESS":
                    phase, fraction, stats = payload
                    self._apply_progress(phase, fraction, stats)
        except queue.Empty:
            pass
        self.after(16, self._poll_log_queue)   # ~60 fps

    def _on_bot_done(self):
        """Called on the main thread once the bot worker thread has exited."""
        self.is_running = False
        self.browse_btn.configure(state="normal", cursor="hand2")
        self.location_reset_btn.configure(state="normal", cursor="hand2")
        self.status_label.configure(text=APP_VERSION, text_color=TEXT_MUTED)
        if self.stop_event.is_set():
            self._apply_progress("STOPPED", 0.0, None)
            self._log_ui_event("Stopped by user.", "error")
        else:
            self._apply_progress("DONE", 1.0, None)
            self._log_ui_event("Process complete.", "success")
        self._validate()

    # ═══════════════════════════════════════════════════════════
    #  LIVE HEADER PROGRESS & PREMIUM CONSOLE RENDERER
    # ═══════════════════════════════════════════════════════════

    _PHASE_STYLES = {
        "READY":      ("#6E7194", "#2A255C", "#C5CBE6", "#756AE6"),
        "STARTING":   ("#38BDF8", "#183654", "#7DD3FC", "#38BDF8"),
        "BROWSER":    ("#38BDF8", "#183654", "#7DD3FC", "#38BDF8"),
        "DRIVER":     ("#38BDF8", "#173C4D", "#67E8F9", "#06B6D4"),
        "LOGIN":      ("#A78BFA", "#2D2566", "#DDD6FE", "#756AE6"),
        "VERIFY":     ("#FFD740", "#3E3019", "#FFE07D", "#F59E0B"),
        "PROFILE":    ("#A78BFA", "#2D2566", "#DDD6FE", "#756AE6"),
        "SCANNING":   ("#C084FC", "#35215C", "#E9D5FF", "#A855F7"),
        "IMAGES":     ("#756AE6", "#2B2466", "#DDD6FE", "#756AE6"),
        "REELS":      ("#EC4899", "#4A1E3D", "#F9A8D4", "#EC4899"),
        "HIGHLIGHTS": ("#F59E0B", "#3F2B16", "#FCD34D", "#F59E0B"),
        "STOPPING":   ("#FFD740", "#3E3019", "#FFE07D", "#F59E0B"),
        "DONE":       ("#56D97E", "#143D30", "#69F0AE", "#00E676"),
        "STOPPED":    ("#FF6B6B", "#451C29", "#FF8A8A", "#FF5252"),
    }

    def _apply_progress(self, phase: str, fraction, stats):
        """Update header status pill, progress bar, and live counters."""
        dot_fg, bg, txt_fg, bar_fg = self._PHASE_STYLES.get(
            phase, self._PHASE_STYLES["READY"]
        )
        self.status_dot.configure(text_color=dot_fg)
        self.phase_badge.configure(text=phase, fg_color=bg, text_color=txt_fg)
        self.progress_bar.configure(progress_color=bar_fg)

        if fraction is None:
            if self._progress_mode != "indeterminate":
                self._progress_mode = "indeterminate"
                self.progress_bar.configure(mode="indeterminate")
                self.progress_bar.start()
        else:
            if self._progress_mode == "indeterminate":
                self.progress_bar.stop()
                self._progress_mode = "determinate"
                self.progress_bar.configure(mode="determinate")
            self.progress_bar.set(max(0.0, min(1.0, float(fraction))))

        if stats:
            self.img_stat_lbl.configure(text=f"IMG {stats.get('images', 0)}")
            self.reel_stat_lbl.configure(text=f"REEL {stats.get('reels', 0)}")
            self.hl_stat_lbl.configure(text=f"HL {stats.get('highlights', 0)}")

    def _log_ui_event(self, message: str, level: str = "normal"):
        """Log a UI-originated message with uniform timestamp + badge styling."""
        self._init_log_state()
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._render_log_line(ts, message, level)
        self._trim_log()

    # Noisy patterns to suppress entirely
    _SUPPRESS = [
        re.compile(r"Typing (username|password)", re.I),
        re.compile(r"Cookie dialog", re.I),
        re.compile(r"Dismissed:", re.I),
        re.compile(r"Format conversion note", re.I),
        re.compile(r"Converted WebP", re.I),
        re.compile(r"Clicking Log In", re.I),
        re.compile(r"Waiting for login form", re.I),
        re.compile(r"window\.scrollBy", re.I),
    ]

    # Live-updating line keys (updates single line in-place instead of spamming)
    _LIVE_RULES = [
        ("geckodriver", re.compile(r"^Downloading geckodriver:", re.I)),
        ("post_scroll", re.compile(r"^\+\d+ posts \(total \d+\)", re.I)),
        ("retry",       re.compile(r"^(Attempt \d+/\d+ failed|Retrying in \d+s)", re.I)),
    ]

    _LEVEL_BADGES = {
        "success":  ("✓", "badge_success"),
        "error":    ("✕", "badge_error"),
        "warning":  ("▲", "badge_warning"),
        "info":     ("▸", "badge_info"),
        "progress": ("◈", "badge_progress"),
        "header":   ("◆", "badge_header"),
        "muted":    ("·", "badge_muted"),
        "normal":   ("•", "badge_normal"),
    }

    _INLINE_TOKEN_RE = re.compile(
        r"(\[\d+/\d+\]|@\w[\w.]*|\b\d{1,3}%|\(\d+\.\d+\s*/\s*\d+\.\d+\s*MB\)|[^\s]+?\.(?:jpg|jpeg|mp4)|geckodriver)",
        re.I,
    )

    # Dedup cooldown in seconds — same message won't repeat within window
    _DEDUP_WINDOW = 3.0

    # Max lines in the log box before trimming old entries
    _MAX_LOG_LINES = 500

    def _init_log_state(self):
        """Initialise smart-log tracking variables and rich Text tags once."""
        if not hasattr(self, "_log_last_msg"):
            self._log_last_msg = ""
            self._log_last_time = 0.0
            self._log_repeat_count = 0
            tw = self.log_box._textbox
            body_cfg = {"lmargin1": 6, "lmargin2": 22, "rmargin": 6, "spacing1": 2, "spacing3": 2}
            tw.tag_configure("ts",       foreground=LOG_TS_FG, font=("Consolas", 9), **body_cfg)
            tw.tag_configure("divider",  foreground=LOG_DIVIDER_FG, font=("Consolas", 10), **body_cfg)

            tw.tag_configure("badge_success",  foreground="#56D97E", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_error",    foreground="#FF6B6B", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_warning",  foreground="#FFD740", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_info",     foreground="#38BDF8", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_progress", foreground="#C084FC", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_header",   foreground="#A78BFA", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_muted",    foreground="#6E7194", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("badge_normal",   foreground="#8B92B8", font=("Consolas", 10, "bold"), **body_cfg)

            tw.tag_configure("success",  foreground="#86EFAC", font=("Consolas", 10), **body_cfg)
            tw.tag_configure("error",    foreground="#FCA5A5", font=("Consolas", 10), **body_cfg)
            tw.tag_configure("warning",  foreground="#FDE68A", font=("Consolas", 10), **body_cfg)
            tw.tag_configure("info",     foreground="#BAE6FD", font=("Consolas", 10), **body_cfg)
            tw.tag_configure("progress", foreground="#E9D5FF", font=("Consolas", 10), **body_cfg)
            tw.tag_configure("header",   foreground="#DDD6FE", font=("Consolas", 10, "bold"), **body_cfg)
            tw.tag_configure("muted",    foreground="#74789C", font=("Consolas", 10), **body_cfg)
            tw.tag_configure("normal",   foreground=LOG_FG,    font=("Consolas", 10), **body_cfg)

            # Inline highlights
            tw.tag_configure("hl_pct",   foreground="#38BDF8", font=("Consolas", 10, "bold"))
            tw.tag_configure("hl_user",  foreground="#F472B6", font=("Consolas", 10, "bold"))
            tw.tag_configure("hl_file",  foreground="#7DD3FC", font=("Consolas", 10))

    def _strip_emojis(self, text: str) -> str:
        """Strip emojis and symbol icons for clean terminal formatting."""
        clean = re.sub(r'[\U00010000-\U0010ffff\u2600-\u27ff\u2300-\u23ff\u2b00-\u2bff\u2000-\u206F]', '', text)
        clean = re.sub(r'\s+', ' ', clean).strip()
        return clean

    def _detect_level(self, text: str) -> str:
        """Detect log level from message content."""
        lower = text.lower()
        if any(w in lower for w in ("saved", "successful", "complete", "ready", "resolved")):
            return "success"
        if any(w in lower for w in ("failed", "error", "critical", "force stop")):
            return "error"
        if any(w in lower for w in ("skipping", "warning", "attempt", "action required", "recaptcha", "2fa", "verification")):
            return "warning"
        if any(w in lower for w in ("collection done", "order:", "download summary", "download complete")):
            return "header"
        if any(w in lower for w in ("processing", "opening post", "opening reel", "opening highlight", "extracting geckodriver")) or ("+" in text and "posts" in lower):
            return "progress"
        if any(w in lower for w in ("configuring", "downloading", "checking geckodriver", "launching firefox", "opening instagram", "navigating", "scrolling", "starting", "scanning profile", "found ", "saving to")):
            return "info"
        if any(w in lower for w in ("closing", "dismissed", "typing", "wait")):
            return "muted"
        return "normal"

    def _smart_log(self, text: str):
        """Filter, deduplicate, colour-code and render a clean log entry."""
        self._init_log_state()

        # Handle multiline blocks cleanly (e.g. summary reports)
        if "\n" in text:
            ts_match = re.match(r"^(\[\d{2}:\d{2}:\d{2}])\s*(.*)$", text, re.S)
            ts_prefix = f"{ts_match.group(1)} " if ts_match else ""
            body = ts_match.group(2) if ts_match else text
            for line in body.splitlines():
                if line.strip():
                    self._smart_log(f"{ts_prefix}{line}")
            return

        # ── 1. Suppress noisy patterns ─────────────────────────
        for pat in self._SUPPRESS:
            if pat.search(text):
                return

        # ── 2. Extract timestamp & raw message ─────────────────
        m = re.match(r"^\[(\d{2}:\d{2}:\d{2})]\s*(.*)$", text.strip())
        if m:
            ts, body = m.group(1), m.group(2).strip()
        else:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            body = text.strip()

        clean_text = self._strip_emojis(body)
        if not clean_text:
            return

        # Divider lines render directly without dedup suppression
        if set(clean_text) <= {"-", "─", "="} and len(clean_text) >= 8:
            self._render_divider()
            self._trim_log()
            return

        # ── 3. In-place live line check ────────────────────────
        live_key = None
        for key, pat in self._LIVE_RULES:
            if pat.search(clean_text):
                live_key = key
                break

        now = time.time()
        if live_key is None:
            if clean_text == self._log_last_msg and (now - self._log_last_time) < self._DEDUP_WINDOW:
                self._log_repeat_count += 1
                return
            self._log_repeat_count = 0
            self._log_last_msg = clean_text
            self._log_last_time = now

        # ── 4. Detect level & render formatted tokens ──────────
        level = self._detect_level(clean_text)
        self._render_log_line(ts, clean_text, level, live_key=live_key)

        # ── 5. Trim buffer if too long ─────────────────────────
        self._trim_log()

    # ── Rich Text insertion helpers ────────────────────────────

    def _render_divider(self):
        self.log_box.configure(state="normal")
        tw = self.log_box._textbox
        tw.insert(END, "  ─────────────────────────────────────────\n", "divider")
        self.log_box.see(END)
        self.log_box.configure(state="disabled")

    def _render_log_line(self, ts: str, text: str, level: str = "normal", live_key: str | None = None):
        self.log_box.configure(state="normal")
        tw = self.log_box._textbox
        badge, badge_tag = self._LEVEL_BADGES.get(level, ("•", "badge_normal"))
        live_tag = f"__live_{live_key}__" if live_key else None

        insert_at = END
        if live_tag:
            ranges = tw.tag_ranges(live_tag)
            if ranges:
                insert_at = str(ranges[0])
                tw.delete(ranges[0], ranges[1])

        def _put(s, tags):
            nonlocal insert_at
            if insert_at == END:
                tw.insert(END, s, tags)
            else:
                tw.insert(insert_at, s, tags)
                insert_at = tw.index(f"{insert_at}+{len(s)}c")

        extra = (live_tag,) if live_tag else ()
        _put(f"{ts} ", ("ts", *extra))
        _put(f"{badge} ", (badge_tag, *extra))

        pos = 0
        for m in self._INLINE_TOKEN_RE.finditer(text):
            if m.start() > pos:
                _put(text[pos:m.start()], (level, *extra))
            tok = m.group(0)
            if tok.startswith("@"):
                tok_tag = "hl_user"
            elif tok.startswith("[") or tok.endswith("%") or "MB)" in tok:
                tok_tag = "hl_pct"
            else:
                tok_tag = "hl_file"
            _put(tok, (level, tok_tag, *extra))
            pos = m.end()
        if pos < len(text):
            _put(text[pos:], (level, *extra))
        _put("\n", (level, *extra))

        self.log_box.see(END)
        self.log_box.configure(state="disabled")

    def _append_log(self, text: str, tag: str = "normal"):
        """Backwards-compatible helper routed through styled renderer."""
        self._init_log_state()
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._render_log_line(ts, text, tag)

    def _trim_log(self):
        """Remove oldest lines when buffer exceeds max."""
        self.log_box.configure(state="normal")
        tw = self.log_box._textbox
        line_count = int(tw.index("end-1c").split(".")[0])
        if line_count > self._MAX_LOG_LINES:
            excess = line_count - self._MAX_LOG_LINES
            tw.delete("1.0", f"{excess + 1}.0")
        self.log_box.configure(state="disabled")

    def _on_copy_enter(self, _event=None):
        if self._copy_feedback_state == "idle":
            self.copy_btn.configure(
                border_color=COPY_BTN_BORDER_HVR,
                text_color="#FFFFFF",
                image=self._icon_copy_hvr,
            )

    def _on_copy_leave(self, _event=None):
        if self._copy_feedback_state == "idle":
            self.copy_btn.configure(
                border_color=COPY_BTN_BORDER,
                text_color=COPY_BTN_TXT,
                image=self._icon_copy_idle,
            )

    def _on_copy_press(self, _event=None):
        self.copy_btn.place_configure(y=self._copy_btn_pos[1] + 1)
        if self._copy_feedback_state == "idle":
            self.copy_btn.configure(
                fg_color=COPY_BTN_PRESS,
                border_color=INPUT_BORDER_FOCUS,
            )

    def _on_copy_release(self, _event=None):
        self.copy_btn.place_configure(y=self._copy_btn_pos[1])
        if self._copy_feedback_state == "idle":
            self.copy_btn.configure(
                fg_color=COPY_BTN_BG,
                border_color=COPY_BTN_BORDER_HVR,
            )

    def _reset_copy_button(self):
        self._copy_reset_after_id = None
        self._copy_feedback_state = "idle"
        self.copy_btn.place_configure(y=self._copy_btn_pos[1])
        self.copy_btn.configure(
            text="COPY LOG",
            image=self._icon_copy_idle,
            fg_color=COPY_BTN_BG,
            hover_color=COPY_BTN_HVR,
            border_color=COPY_BTN_BORDER,
            text_color=COPY_BTN_TXT,
        )

    def _copy_logs(self):
        self.log_box.configure(state="normal")
        content = self.log_box._textbox.get("1.0", END).strip()
        self.log_box.configure(state="disabled")

        if self._copy_reset_after_id is not None:
            self.after_cancel(self._copy_reset_after_id)
            self._copy_reset_after_id = None

        if content:
            self.clipboard_clear()
            self.clipboard_append(content)
            self._copy_feedback_state = "copied"
            self.copy_btn.configure(
                text="COPIED!",
                image=self._icon_copy_ok,
                fg_color=COPY_BTN_OK_BG,
                hover_color=COPY_BTN_OK_BG,
                border_color=COPY_BTN_OK_BORDER,
                text_color=COPY_BTN_OK_TXT,
            )
            self._copy_reset_after_id = self.after(1600, self._reset_copy_button)
        else:
            self._copy_feedback_state = "empty"
            self.copy_btn.configure(
                text="NO LOGS",
                image=self._icon_copy_idle,
                fg_color=COPY_BTN_WARN_BG,
                hover_color=COPY_BTN_WARN_BG,
                border_color=COPY_BTN_WARN_BORDER,
                text_color=COPY_BTN_WARN_TXT,
            )
            self._copy_reset_after_id = self.after(1200, self._reset_copy_button)

    def _clear_logs(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", END)
        self.log_box.configure(state="disabled")
        if hasattr(self, "_log_last_msg"):
            self._log_last_msg = ""
            self._log_last_time = 0.0
            self._log_repeat_count = 0
        if not self.is_running:
            self._apply_progress("READY", 0.0, {"images": 0, "reels": 0, "highlights": 0})

    # ── Close ──────────────────────────────────────────────────

    def _on_close(self):
        self.stop_event.set()
        bot = self.active_bot
        if bot is not None:
            bot.force_stop()
        th = self.bot_thread
        if th is not None and th.is_alive():
            th.join(timeout=1.0)
        self.destroy()


# ═══════════════════════════════════════════════════════════════
#  STANDALONE LAUNCH
# ═══════════════════════════════════════════════════════════════

def launch():
    """Launch the INSTAJECTION desktop application."""
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = InstajectionApp()
    app.mainloop()


if __name__ == "__main__":
    launch()
