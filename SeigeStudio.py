import io
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from tkinter import filedialog
import tkinter as tk
from PIL import Image, ImageOps, ImageTk

import customtkinter as ctk
from tkinterdnd2 import DND_FILES, TkinterDnD

import SeigeClipper
import SeigeEditor


BASE_DIR = Path(__file__).resolve().parent
MUSIC_DIR = BASE_DIR / "music_library"
LIBRARY_FILE = BASE_DIR / "music_library.json"
MUSIC_DIR.mkdir(parents=True, exist_ok=True)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")


class SliderTooltip:
    def __init__(self, widget, text_getter):
        self.widget = widget
        self.text_getter = text_getter
        self.tip = None
        widget.bind("<Enter>", self.show)
        widget.bind("<Leave>", self.hide)
        widget.bind("<Motion>", self.update)

    def show(self, _event=None):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + 18
        y = self.widget.winfo_rooty() - 32
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        self.label = tk.Label(
            self.tip,
            text=self.text_getter(),
            bg="#F2B84B",
            fg="#11151B",
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=4,
        )
        self.label.pack()

    def update(self, _event=None):
        if self.tip:
            self.label.configure(text=self.text_getter())

    def hide(self, _event=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


class GuiStream(io.TextIOBase):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def write(self, text):
        if text:
            self.callback(text)
        return len(text)

    def flush(self):
        pass


class SiegeStudio(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title("SIEGE STUDIO // Clipping & Retention Suite")
        self.geometry("1280x820")
        self.minsize(1040, 680)
        self.configure(bg="#11151B")
        self.background_image = None
        self.background_photo = None
        self.background_label = None

        self.source_path = None
        self.edit_clip_path = None
        self.busy = False
        self.music_library = self.load_music_library()

        self.build_ui()
        self.refresh_music_library()
        self.refresh_clip_list()

    def load_music_library(self):
        if LIBRARY_FILE.is_file():
            try:
                data = json.loads(LIBRARY_FILE.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except json.JSONDecodeError:
                pass
        return []

    def save_music_library(self):
        LIBRARY_FILE.write_text(
            json.dumps(self.music_library, indent=2),
            encoding="utf-8",
        )

    def create_background(self):
        background_path = BASE_DIR / "GUI_background.jpg"
        if background_path.is_file():
            self.background_image = Image.open(background_path).convert("RGB")
        else:
            self.background_image = Image.new(
                "RGB",
                (1280, 820),
                (17, 21, 27),
            )
        self.background_label = tk.Label(
            self,
            bd=0,
            highlightthickness=0,
            bg="#11151B",
        )
        self.background_label.place(
            relx=0,
            rely=0,
            relwidth=1,
            relheight=1,
        )
        self.resize_background()
        self.bind("<Configure>", self.on_window_configure)

    def add_page_background(self, page):
        if not hasattr(self, "page_backgrounds"):
            self.page_backgrounds = []
        label = ctk.CTkLabel(
            page,
            text="",
            fg_color="transparent",
            corner_radius=0,
        )
        label.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.page_backgrounds.append(label)

    def on_window_configure(self, _event=None):
        if hasattr(self, "_background_resize_job"):
            self.after_cancel(self._background_resize_job)
        self._background_resize_job = self.after(
            100,
            self.resize_background,
        )

    def resize_background(self):
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        if not self.background_image:
            return
        fitted = ImageOps.fit(
            self.background_image,
            (width, height),
            method=Image.Resampling.LANCZOS,
        )
        if hasattr(self, "background_label"):
            self.background_photo = ImageTk.PhotoImage(fitted)
            self.background_label.configure(image=self.background_photo)
        if hasattr(self, "sidebar_background"):
            sidebar_width = max(220, getattr(self, "_sidebar_width", 220))
            sidebar_image = ImageOps.fit(
                fitted,
                (sidebar_width, height),
                method=Image.Resampling.LANCZOS,
            )
            self.sidebar_photo = ctk.CTkImage(
                light_image=sidebar_image,
                dark_image=sidebar_image,
                size=(sidebar_width, height),
            )
            self.sidebar_background.configure(image=self.sidebar_photo)

        if hasattr(self, "main_background"):
            main_width = max(1, width - getattr(self, "_sidebar_width", 220))
            main_image = fitted.crop(
                (
                    width - main_width,
                    0,
                    width,
                    height,
                )
            ).resize((main_width, height), Image.Resampling.LANCZOS)
            self.main_photo = ctk.CTkImage(
                light_image=main_image,
                dark_image=main_image,
                size=(main_width, height),
            )
            self.main_background.configure(image=self.main_photo)

        if hasattr(self, "page_backgrounds"):
            page_width = max(1, width - getattr(self, "_sidebar_width", 220))
            page_height = max(1, height)
            page_image = fitted.crop(
                (
                    width - page_width,
                    0,
                    width,
                    height,
                )
            ).resize((page_width, page_height), Image.Resampling.LANCZOS)
            self.page_photo = ctk.CTkImage(
                light_image=page_image,
                dark_image=page_image,
                size=(page_width, page_height),
            )
            for label in self.page_backgrounds:
                label.configure(image=self.page_photo)

    def build_ui(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)

        sidebar = ctk.CTkFrame(
            self,
            width=220,
            fg_color="transparent",
            corner_radius=0,
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        self._sidebar_width = 220
        self.sidebar_background = ctk.CTkLabel(
            sidebar,
            text="",
            fg_color="transparent",
            corner_radius=0,
        )
        self.sidebar_background.place(
            relx=0,
            rely=0,
            relwidth=1,
            relheight=1,
        )

        ctk.CTkLabel(
            sidebar,
            text="SIEGE",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color="#F2B84B",
        ).pack(pady=(24, 0))
        ctk.CTkLabel(
            sidebar,
            text="STUDIO",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#9DA7B4",
        ).pack(pady=(0, 24))

        nav = ctk.CTkSegmentedButton(
            sidebar,
            values=["CLIP", "EDIT", "MUSIC", "OUTPUT"],
            command=self.switch_page,
            fg_color="#11151B",
            selected_color="#B94A48",
            selected_hover_color="#D25C59",
            unselected_color="#252B35",
            unselected_hover_color="#303746",
            text_color="#FFFFFF",
            corner_radius=4,
        )
        nav.set("CLIP")
        nav.pack(fill="x", padx=16, pady=(0, 18))
        self.nav = nav

        ctk.CTkLabel(
            sidebar,
            text="ACTIVE SOURCE",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#7F8793",
        ).pack(anchor="w", padx=18)
        self.source_label = ctk.CTkLabel(
            sidebar,
            text="No file selected",
            font=ctk.CTkFont(size=12),
            text_color="#FFFFFF",
            wraplength=180,
            justify="left",
        )
        self.source_label.pack(anchor="w", padx=18, pady=(6, 10))

        ctk.CTkButton(
            sidebar,
            text="BROWSE VIDEO",
            command=self.browse_source,
            fg_color="#242B38",
            hover_color="#30394A",
            border_width=1,
            border_color="#4A5568",
            corner_radius=4,
        ).pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkLabel(
            sidebar,
            text="SYSTEM",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#7F8793",
        ).pack(anchor="w", padx=18, pady=(18, 6))
        self.status_label = ctk.CTkLabel(
            sidebar,
            text="READY",
            text_color="#75D6A5",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.status_label.pack(anchor="w", padx=18)

        main = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, weight=1)
        self.main_background = ctk.CTkLabel(
            main,
            text="",
            fg_color="transparent",
            corner_radius=0,
        )
        self.main_background.place(
            relx=0,
            rely=0,
            relwidth=1,
            relheight=1,
        )


        self.pages = {}
        self.build_clip_page(main)
        self.build_edit_page(main)
        self.build_music_page(main)
        self.build_output_page(main)

        self.switch_page("CLIP")

        bottom = ctk.CTkFrame(
            main,
            height=76,
            fg_color="transparent",
            corner_radius=0,
        )
        bottom.grid(row=1, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)

        self.progress = ctk.CTkProgressBar(
            bottom,
            height=12,
            progress_color="#B94A48",
            fg_color="#252B35",
        )
        self.progress.set(0)
        self.progress.grid(row=0, column=0, sticky="ew", padx=20, pady=(12, 4))

        self.progress_label = ctk.CTkLabel(
            bottom,
            text="0%",
            text_color="#FFFFFF",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.progress_label.grid(row=0, column=1, padx=(0, 20), pady=(12, 4))

        self.create_background()
        self.after(100, lambda: (sidebar.lift(), main.lift(), bottom.lift()))

    def page_header(self, parent, title, subtitle):
        header = ctk.CTkFrame(parent, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(18, 10))
        ctk.CTkLabel(
            header,
            text=title,
            font=ctk.CTkFont(size=26, weight="bold"),
            text_color="#FFFFFF",
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color="#9DA7B4",
        ).pack(anchor="w", pady=(2, 0))
        return header

    def build_clip_page(self, parent):
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        self.pages["CLIP"] = page
        self.add_page_background(page)
        self.page_header(
            page,
            "CLIP DETECTION",
            "Find high-action moments and create vertical Shorts.",
        )

        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 10))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        drop = ctk.CTkFrame(
            body,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        drop.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=8)
        ctk.CTkLabel(
            drop,
            text="DROP RECORDING HERE",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color="#F2B84B",
        ).pack(pady=(30, 8))
        ctk.CTkLabel(
            drop,
            text="MP4, MKV, MOV, or AVI",
            text_color="#9DA7B4",
        ).pack()
        ctk.CTkButton(
            drop,
            text="CHOOSE FILE",
            command=self.browse_source,
            fg_color="#B94A48",
            hover_color="#D25C59",
            corner_radius=4,
        ).pack(pady=(18, 30))
        try:
            drop.drop_target_register(DND_FILES)
            drop.dnd_bind("<<Drop>>", self.on_drop_source)
        except Exception:
            pass

        options = ctk.CTkFrame(
            body,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        options.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=8)

        ctk.CTkLabel(
            options,
            text="DETECTION PROFILE",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=18, pady=(16, 8))

        self.detect_mode = ctk.CTkSegmentedButton(
            options,
            values=["both", "visual", "audio"],
            fg_color="#11151B",
            selected_color="#3D596D",
            selected_hover_color="#4E718A",
            unselected_color="#252B35",
            corner_radius=4,
        )
        self.detect_mode.set("both")
        self.detect_mode.pack(fill="x", padx=18)

        ctk.CTkLabel(
            options,
            text="VERTICAL LAYOUT",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=18, pady=(16, 8))
        self.layout_mode = ctk.CTkSegmentedButton(
            options,
            values=["blur_stack", "crop"],
            fg_color="#11151B",
            selected_color="#4A5F9B",
            selected_hover_color="#6078C4",
            unselected_color="#252B35",
            corner_radius=4,
        )
        self.layout_mode.set("blur_stack")
        self.layout_mode.pack(fill="x", padx=18)

        pre_header = ctk.CTkFrame(options, fg_color="transparent")
        pre_header.pack(fill="x", padx=18, pady=(16, 2))
        ctk.CTkLabel(
            pre_header,
            text="PRE-ROLL",
            text_color="#9DA7B4",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(side="left")
        self.pre_roll_label = ctk.CTkLabel(
            pre_header,
            text="6 seconds",
            text_color="#F2B84B",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.pre_roll_label.pack(side="right")

        self.pre_roll = ctk.CTkSlider(
            options,
            from_=2,
            to=12,
            number_of_steps=10,
            progress_color="#B94A48",
            button_color="#F2B84B",
            button_hover_color="#FFD166",
            command=self.update_pre_roll,
        )
        self.pre_roll.set(6)
        self.pre_roll.pack(fill="x", padx=18)
        SliderTooltip(self.pre_roll, lambda: f"{int(round(self.pre_roll.get()))} seconds")

        post_header = ctk.CTkFrame(options, fg_color="transparent")
        post_header.pack(fill="x", padx=18, pady=(12, 2))
        ctk.CTkLabel(
            post_header,
            text="POST-ROLL",
            text_color="#9DA7B4",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(side="left")
        self.post_roll_label = ctk.CTkLabel(
            post_header,
            text="18 seconds",
            text_color="#F2B84B",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.post_roll_label.pack(side="right")

        self.post_roll = ctk.CTkSlider(
            options,
            from_=8,
            to=30,
            number_of_steps=22,
            progress_color="#B94A48",
            button_color="#F2B84B",
            button_hover_color="#FFD166",
            command=self.update_post_roll,
        )
        self.post_roll.set(18)
        self.post_roll.pack(fill="x", padx=18)
        SliderTooltip(self.post_roll, lambda: f"{int(round(self.post_roll.get()))} seconds")

        self.clip_nvenc = ctk.CTkSwitch(
            options,
            text="NVIDIA NVENC",
            progress_color="#B94A48",
            button_color="#F2B84B",
            button_hover_color="#FFD166",
        )
        self.clip_nvenc.select()
        self.clip_nvenc.pack(anchor="w", padx=18, pady=(16, 8))

        ctk.CTkButton(
            options,
            text="CLIP RECORDING",
            command=self.start_clipping,
            fg_color="#B94A48",
            hover_color="#D25C59",
            height=44,
            corner_radius=4,
        ).pack(fill="x", padx=18, pady=(8, 16))

        ctk.CTkButton(
            page,
            text="OPEN CLIPS FOLDER",
            command=self.open_clips_folder,
            fg_color="#242B38",
            hover_color="#30394A",
            corner_radius=4,
        ).pack(anchor="e", padx=24, pady=(0, 12))

    def build_edit_page(self, parent):
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        self.pages["EDIT"] = page
        self.add_page_background(page)
        self.page_header(
            page,
            "CLIP EDITOR",
            "Apply title hooks, captions, music, and Gemini scoring.",
        )

        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 10))
        body.grid_columnconfigure((0, 1), weight=1)

        left = ctk.CTkFrame(
            body,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=8)

        ctk.CTkLabel(
            left,
            text="CLIP SOURCE",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16, pady=(14, 6))
        self.edit_source_label = ctk.CTkLabel(
            left,
            text="No clip selected",
            wraplength=420,
            text_color="#FFFFFF",
        )
        self.edit_source_label.pack(anchor="w", padx=16)
        ctk.CTkButton(
            left,
            text="SELECT CLIP",
            command=self.browse_edit_clip,
            fg_color="#242B38",
            hover_color="#30394A",
            corner_radius=4,
        ).pack(fill="x", padx=16, pady=(8, 12))

        ctk.CTkLabel(
            left,
            text="TITLE HOOK",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16)
        self.title_entry = ctk.CTkEntry(
            left,
            placeholder_text="Gemini or manual title...",
            height=40,
            fg_color="#11151B",
            border_color="#303746",
        )
        self.title_entry.pack(fill="x", padx=16, pady=(6, 8))

        title_buttons = ctk.CTkFrame(left, fg_color="transparent")
        title_buttons.pack(fill="x", padx=16)
        ctk.CTkButton(
            title_buttons,
            text="SCRAP TITLES",
            command=self.scrape_title_ideas,
            fg_color="#B94A48",
            hover_color="#D25C59",
            corner_radius=4,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ctk.CTkButton(
            title_buttons,
            text="USE GEMINI",
            command=self.generate_single_title,
            fg_color="#4A5F9B",
            hover_color="#6078C4",
            corner_radius=4,
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        ctk.CTkLabel(
            left,
            text="FULL CLIP CAPTION",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16, pady=(16, 4))
        self.caption_entry = ctk.CTkEntry(
            left,
            placeholder_text="Optional on-screen caption...",
            height=38,
            fg_color="#11151B",
            border_color="#303746",
        )
        self.caption_entry.pack(fill="x", padx=16)

        ctk.CTkButton(
            left,
            text="LOAD SRT / ASS",
            command=self.browse_subtitles,
            fg_color="#242B38",
            hover_color="#30394A",
            corner_radius=4,
        ).pack(fill="x", padx=16, pady=(10, 4))
        self.auto_captions = ctk.CTkSwitch(
            left,
            text="AUTO CAPTIONS (WHISPER)",
            progress_color="#B94A48",
            button_color="#F2B84B",
        )
        self.auto_captions.pack(anchor="w", padx=16, pady=(6, 12))

        right = ctk.CTkFrame(
            body,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=8)

        ctk.CTkLabel(
            right,
            text="BACKGROUND MUSIC",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16, pady=(14, 6))
        self.music_choice = ctk.CTkComboBox(
            right,
            values=["No music"],
            fg_color="#11151B",
            border_color="#303746",
            button_color="#303746",
            button_hover_color="#3D4656",
        )
        self.music_choice.set("No music")
        self.music_choice.pack(fill="x", padx=16)
        ctk.CTkButton(
            right,
            text="BROWSE LOCAL TRACK",
            command=self.browse_music,
            fg_color="#242B38",
            hover_color="#30394A",
            corner_radius=4,
        ).pack(fill="x", padx=16, pady=(8, 12))

        ctk.CTkLabel(
            right,
            text="ORIGINAL AUDIO",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16)
        self.original_volume = ctk.CTkSlider(
            right,
            from_=0,
            to=1.5,
            number_of_steps=15,
            progress_color="#4A5F9B",
            button_color="#F2B84B",
        )
        self.original_volume.set(1)
        self.original_volume.pack(fill="x", padx=16, pady=(4, 10))

        ctk.CTkLabel(
            right,
            text="MUSIC VOLUME",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16)
        self.music_volume = ctk.CTkSlider(
            right,
            from_=0,
            to=0.5,
            number_of_steps=20,
            progress_color="#B94A48",
            button_color="#F2B84B",
        )
        self.music_volume.set(0.12)
        self.music_volume.pack(fill="x", padx=16, pady=(4, 12))

        ctk.CTkLabel(
            right,
            text="TITLE IDEAS",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9DA7B4",
        ).pack(anchor="w", padx=16)
        self.idea_frame = ctk.CTkScrollableFrame(
            right,
            height=132,
            fg_color="#11151B",
        )
        self.idea_frame.pack(fill="both", expand=True, padx=16, pady=(6, 12))

        ctk.CTkButton(
            right,
            text="RENDER EDITED CLIP",
            command=self.start_edit,
            fg_color="#B94A48",
            hover_color="#D25C59",
            height=44,
            corner_radius=4,
        ).pack(fill="x", padx=16, pady=(0, 16))

    def build_music_page(self, parent):
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        self.pages["MUSIC"] = page
        self.add_page_background(page)
        self.page_header(
            page,
            "MUSIC LIBRARY",
            "Store local tracks and direct download links for edits.",
        )

        toolbar = ctk.CTkFrame(page, fg_color="transparent")
        toolbar.pack(fill="x", padx=24, pady=(4, 8))
        ctk.CTkButton(
            toolbar,
            text="ADD LOCAL SONG",
            command=self.add_local_song,
            fg_color="#B94A48",
            hover_color="#D25C59",
            corner_radius=4,
        ).pack(side="left")
        ctk.CTkButton(
            toolbar,
            text="ADD / DOWNLOAD URL",
            command=self.add_song_url,
            fg_color="#4A5F9B",
            hover_color="#6078C4",
            corner_radius=4,
        ).pack(side="left", padx=8)
        ctk.CTkButton(
            toolbar,
            text="REMOVE SELECTED",
            command=self.remove_selected_song,
            fg_color="#242B38",
            hover_color="#30394A",
            corner_radius=4,
        ).pack(side="right")

        frame = ctk.CTkFrame(
            page,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        frame.pack(fill="both", expand=True, padx=24, pady=(4, 18))

        self.music_list = ctk.CTkScrollableFrame(frame, fg_color="#171C24")
        self.music_list.pack(fill="both", expand=True, padx=8, pady=8)

    def build_output_page(self, parent):
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        self.pages["OUTPUT"] = page
        self.add_page_background(page)
        self.page_header(
            page,
            "OUTPUT & DIAGNOSTICS",
            "Gemini suggestions and the live render console.",
        )

        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 18))
        body.grid_columnconfigure((0, 1), weight=1)
        body.grid_rowconfigure(0, weight=1)

        suggestion = ctk.CTkFrame(
            body,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        suggestion.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(
            suggestion,
            text="SUGGESTION BOX",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#F2B84B",
        ).pack(anchor="w", padx=12, pady=(12, 6))
        self.suggestion_box = ctk.CTkTextbox(
            suggestion,
            fg_color="#11151B",
            text_color="#D5DBE5",
            wrap="word",
        )
        self.suggestion_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        output = ctk.CTkFrame(
            body,
            fg_color="transparent",
            border_width=1,
            border_color="#303746",
            corner_radius=8,
        )
        output.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(
            output,
            text="OUTPUT CONSOLE",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#75D6A5",
        ).pack(anchor="w", padx=12, pady=(12, 6))
        self.output_box = ctk.CTkTextbox(
            output,
            fg_color="#11151B",
            text_color="#D5DBE5",
            wrap="word",
        )
        self.output_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def switch_page(self, name):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, lambda: self.switch_page(name))
            return
        for page_name, page in self.pages.items():
            page.grid_remove()
        self.pages[name].grid()

    def set_status(self, text, color="#75D6A5"):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, lambda: self.set_status(text, color))
            return
        self.status_label.configure(text=text, text_color=color)

    def update_pre_roll(self, value):
        seconds = int(round(float(value)))
        self.pre_roll_label.configure(text=f"{seconds} seconds")

    def update_post_roll(self, value):
        seconds = int(round(float(value)))
        self.post_roll_label.configure(text=f"{seconds} seconds")

    def set_progress(self, value):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, lambda: self.set_progress(value))
            return
        value = max(0, min(100, value)) / 100
        self.progress.set(value)
        self.progress_label.configure(text=f"{int(value * 100)}%")

    def append_output(self, text):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, lambda: self.append_output(text))
            return
        self.output_box.insert("end", text)
        self.output_box.see("end")

    def append_suggestion(self, text):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, lambda: self.append_suggestion(text))
            return
        self.suggestion_box.insert("end", text)
        self.suggestion_box.see("end")

    def on_drop_source(self, event):
        files = self.tk.splitlist(event.data)
        if files:
            self.set_source(files[0])

    def normalize_selected_path(self, value):
        return Path(value.strip().strip("{}").strip('"').strip("'"))

    def browse_source(self):
        path = filedialog.askopenfilename(
            title="Choose a recording",
            filetypes=[
                ("Video", "*.mp4 *.mkv *.mov *.avi *.webm"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.set_source(path)

    def set_source(self, value):
        path = self.normalize_selected_path(value)
        if not path.is_file():
            self.append_output(f"File not found: {path}\n")
            return
        self.source_path = path
        self.source_label.configure(text=str(path))
        self.edit_source_label.configure(text=str(path))
        self.edit_clip_path = path
        self.append_output(f"Selected source: {path}\n")

    def browse_edit_clip(self):
        path = filedialog.askopenfilename(
            title="Choose a clip",
            filetypes=[("Video", "*.mp4 *.mkv *.mov *.avi"), ("All files", "*.*")],
        )
        if path:
            path_obj = Path(path)
            self.edit_clip_path = path_obj
            self.edit_source_label.configure(text=str(path_obj))
            self.append_output(f"Selected clip: {path_obj}\n")

    def browse_subtitles(self):
        path = filedialog.askopenfilename(
            title="Choose subtitles",
            filetypes=[("Subtitles", "*.srt *.ass"), ("All files", "*.*")],
        )
        if path:
            self.subtitle_path = Path(path)
            self.append_output(f"Selected subtitles: {path}\n")

    def browse_music(self):
        path = filedialog.askopenfilename(
            title="Choose music",
            filetypes=[
                ("Audio", "*.mp3 *.wav *.m4a *.aac *.ogg *.flac"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.music_choice.set(path)
            self.append_output(f"Selected local music: {path}\n")

    def refresh_clip_list(self):
        pass

    def open_clips_folder(self):
        folder = (
            self.source_path.parent / "clips"
            if self.source_path
            else BASE_DIR / "clips"
        )
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    def start_clipping(self):
        if self.busy:
            return
        if not self.source_path:
            self.append_output("Select or drop a recording first.\n")
            return

        clipping_options = {
            "detect_mode": self.detect_mode.get(),
            "layout": self.layout_mode.get(),
            "use_nvenc": bool(self.clip_nvenc.get()),
            "pre_roll": float(self.pre_roll.get()),
            "post_roll": float(self.post_roll.get()),
        }
        self.busy = True
        self.set_status("SCANNING", "#F2B84B")
        self.set_progress(2)
        thread = threading.Thread(
            target=self.clipping_worker,
            args=(clipping_options,),
            daemon=True,
        )
        thread.start()

    def clipping_worker(self, clipping_options):
        original_stdout = __import__("sys").stdout
        original_stderr = __import__("sys").stderr

        def redirect(text):
            self.append_output(text)
            text_lower = text.lower()
            if "audio scan" in text_lower:
                self.set_progress(35)
            elif "ocr scan:" in text_lower:
                import re

                match = re.search(r"(\d+(?:\.\d+)?)%", text)
                if match:
                    pct = float(match.group(1))
                    self.set_progress(35 + pct * 0.45)
            elif "rendering clip" in text_lower:
                self.set_progress(82)

        stream = GuiStream(redirect)
        try:
            __import__("sys").stdout = stream
            __import__("sys").stderr = stream

            SeigeClipper.DETECT_MODE = clipping_options["detect_mode"]
            SeigeClipper.LAYOUT = clipping_options["layout"]
            SeigeClipper.USE_NVENC = clipping_options["use_nvenc"]
            SeigeClipper.PRE_ROLL_SEC = clipping_options["pre_roll"]
            SeigeClipper.POST_ROLL_SEC = clipping_options["post_roll"]

            start_wall = time.time()
            ffmpeg = SeigeClipper.find_ffmpeg()
            use_nvenc, reason = SeigeClipper.select_encoder(ffmpeg)
            if use_nvenc:
                self.append_output("Encoder: NVIDIA NVENC\n")
            else:
                self.append_output(f"Encoder fallback: CPU libx264 ({reason})\n")

            tess, tess_reason = SeigeClipper.configure_tesseract()
            duration = SeigeClipper.get_video_duration(ffmpeg, self.source_path)
            width, height = SeigeClipper.get_video_dimensions(ffmpeg, self.source_path)

            audio_hits = []
            visual_hits = []
            if SeigeClipper.DETECT_MODE in ("both", "audio"):
                audio_hits = SeigeClipper.find_audio_spikes(
                    ffmpeg,
                    self.source_path,
                    start_wall,
                )
            if SeigeClipper.DETECT_MODE in ("both", "visual"):
                visual_hits = SeigeClipper.find_kill_moments_visual(
                    ffmpeg,
                    self.source_path,
                    duration,
                    width,
                    height,
                    start_wall,
                    tess is not None,
                    tess_reason,
                )

            moments = SeigeClipper.match_and_dedupe(
                audio_hits,
                visual_hits,
                start_wall,
            )
            if not moments:
                self.append_output("No moments detected.\n")
                self.set_progress(100)
                self.set_status("READY", "#75D6A5")
                return

            SeigeClipper.render_clips(
                ffmpeg,
                self.source_path,
                moments,
                duration,
                use_nvenc,
            )
            self.set_progress(100)
            self.set_status("CLIPS READY", "#75D6A5")
            self.append_output(
                f"Created {len(moments)} clips in "
                f"{self.source_path.parent / 'clips'}\n"
            )
            self.switch_page("EDIT")
        except Exception as exc:
            self.append_output(f"Error: {exc}\n")
            self.set_status("ERROR", "#E06C75")
        finally:
            __import__("sys").stdout = original_stdout
            __import__("sys").stderr = original_stderr
            self.busy = False

    def scrape_title_ideas(self):
        if not self.edit_clip_path or not self.edit_clip_path.is_file():
            self.append_output("Select a clip before requesting title ideas.\n")
            return
        thread = threading.Thread(target=self.title_ideas_worker, daemon=True)
        thread.start()

    def title_ideas_worker(self):
        self.set_status("GEMINI TITLES", "#F2B84B")
        try:
            SeigeEditor.load_env_file()
            duration = SeigeEditor.get_video_duration(
                SeigeEditor.find_ffmpeg(),
                self.edit_clip_path,
            )
            titles = SeigeEditor.generate_gemini_title_ideas(
                self.edit_clip_path,
                duration,
                getattr(self, "subtitle_path", None),
                "gemini-3.5-flash-lite",
                "GEMINI_API_KEY",
                5,
            )
            self.after(0, lambda: self.populate_title_ideas(titles))
            self.append_suggestion(
                "GEMINI TITLE IDEAS\n" + "\n".join(f"- {title}" for title in titles) + "\n\n"
            )
            self.set_status("READY", "#75D6A5")
        except Exception as exc:
            self.append_output(f"Title ideas error: {exc}\n")
            self.set_status("ERROR", "#E06C75")

    def populate_title_ideas(self, titles):
        for widget in self.idea_frame.winfo_children():
            widget.destroy()
        self.idea_frame.grid_columnconfigure(0, weight=1)
        for title in titles:
            button = ctk.CTkButton(
                self.idea_frame,
                text=title,
                fg_color="#242B38",
                hover_color="#30394A",
                text_color="#FFFFFF",
                anchor="w",
                corner_radius=4,
                command=lambda value=title: self.apply_title_idea(value),
            )
            button.pack(fill="x", pady=3)

    def apply_title_idea(self, title):
        self.title_entry.delete(0, "end")
        self.title_entry.insert(0, title)

    def generate_single_title(self):
        if not self.edit_clip_path or not self.edit_clip_path.is_file():
            self.append_output("Select a clip before generating a title.\n")
            return
        thread = threading.Thread(target=self.single_title_worker, daemon=True)
        thread.start()

    def single_title_worker(self):
        self.set_status("GEMINI TITLE", "#F2B84B")
        try:
            SeigeEditor.load_env_file()
            ffmpeg = SeigeEditor.find_ffmpeg()
            duration = SeigeEditor.get_video_duration(ffmpeg, self.edit_clip_path)
            title = SeigeEditor.generate_gemini_title(
                self.edit_clip_path,
                duration,
                getattr(self, "subtitle_path", None),
                "gemini-3.5-flash-lite",
                "GEMINI_API_KEY",
            )
            self.after(0, lambda: self.apply_title_idea(title))
            self.append_suggestion(f"Selected Gemini title:\n{title}\n\n")
            self.set_status("READY", "#75D6A5")
        except Exception as exc:
            self.append_output(f"Gemini title error: {exc}\n")
            self.set_status("ERROR", "#E06C75")

    def start_edit(self):
        if self.busy:
            return
        if not self.edit_clip_path or not self.edit_clip_path.is_file():
            self.append_output("Select a clip before editing.\n")
            return

        edit_options = {
            "title": self.title_entry.get().strip() or None,
            "caption": self.caption_entry.get().strip() or None,
            "music": self.get_selected_music(),
            "subtitle": getattr(self, "subtitle_path", None),
            "auto_captions": bool(self.auto_captions.get()),
            "original_volume": float(self.original_volume.get()),
            "music_volume": float(self.music_volume.get()),
        }
        self.busy = True
        self.set_status("EDITING", "#F2B84B")
        self.set_progress(5)
        thread = threading.Thread(
            target=self.edit_worker,
            args=(edit_options,),
            daemon=True,
        )
        thread.start()

    def edit_worker(self, edit_options):
        try:
            SeigeEditor.load_env_file()
            ffmpeg = SeigeEditor.find_ffmpeg()
            ffprobe = SeigeEditor.find_ffprobe(ffmpeg)
            probe = SeigeEditor.probe_media(ffprobe, self.edit_clip_path)
            duration = SeigeEditor.get_video_duration(
                ffmpeg,
                self.edit_clip_path,
            )
            width, height = SeigeEditor.get_video_dimensions(
                ffmpeg,
                self.edit_clip_path,
            )
            source_audio = SeigeEditor.has_audio(probe)

            before = None
            try:
                before = SeigeEditor.gemini_virality_analysis(
                    self.edit_clip_path,
                    duration,
                    width,
                    height,
                    source_audio,
                    edit_options["subtitle"],
                    "gemini-3.5-flash-lite",
                    "GEMINI_API_KEY",
                    edit_options["title"],
                    edit_options["caption"],
                    edit_options["music"],
                    "before editing",
                )
                self.append_output(
                    f"Gemini before score: {before['score']}/100\n"
                )
            except Exception as exc:
                self.append_output(f"Before score skipped: {exc}\n")

            title = edit_options["title"]
            caption = edit_options["caption"]
            music = edit_options["music"]
            subtitle = edit_options["subtitle"]

            if edit_options["auto_captions"]:
                subtitle = SeigeEditor.generate_whisper_srt(
                    self.edit_clip_path,
                    self.edit_clip_path.parent
                    / f"{self.edit_clip_path.stem}_captions.srt",
                    "base",
                )

            output_path = (
                self.edit_clip_path.parent
                / "edited"
                / f"{self.edit_clip_path.stem}_edited.mp4"
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            filters = [
                SeigeEditor.build_post_filter(
                    title,
                    caption,
                    subtitle,
                    width,
                    height,
                )
            ]

            if music:
                if source_audio:
                    filters.append(
                        f"[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                        f"volume={edit_options['original_volume']}[orig]"
                    )
                    filters.append(
                        f"[1:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                        f"volume={edit_options['music_volume']},aloop=loop=-1:size=2e+09,"
                        f"atrim=duration={duration:.3f}[music]"
                    )
                    filters.append(
                        "[orig][music]amix=inputs=2:duration=first:"
                        "dropout_transition=2:normalize=0[aout]"
                    )
                else:
                    filters.append(
                        f"[1:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                        f"volume={edit_options['music_volume']},aloop=loop=-1:size=2e+09,"
                        f"atrim=duration={duration:.3f}[aout]"
                    )
            elif source_audio:
                filters.append(
                    f"[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo,"
                    f"volume={edit_options['original_volume']}[aout]"
                )

            use_nvenc, reason = SeigeClipper.select_encoder(ffmpeg)
            encoder_args = (
                ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23"]
                if use_nvenc
                else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
            )

            cmd = [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(self.edit_clip_path),
            ]
            if music:
                cmd.extend(["-i", str(music)])
            cmd.extend(
                [
                    "-filter_complex",
                    ";".join(filters),
                    "-map",
                    "[vout]",
                ]
            )
            if music or source_audio:
                cmd.extend(["-map", "[aout]"])
            cmd.extend(
                [
                    *encoder_args,
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-r",
                    "30",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ]
            )

            self.set_progress(70)
            self.append_output(
                f"Rendering edited clip with "
                f"{'NVENC' if use_nvenc else 'CPU libx264'}...\n"
            )
            subprocess.run(cmd, check=True)
            self.set_progress(90)

            try:
                after_probe = SeigeEditor.probe_media(ffprobe, output_path)
                after_duration = SeigeEditor.get_video_duration(
                    ffmpeg,
                    output_path,
                )
                after_width, after_height = SeigeEditor.get_video_dimensions(
                    ffmpeg,
                    output_path,
                )
                after = SeigeEditor.gemini_virality_analysis(
                    output_path,
                    after_duration,
                    after_width,
                    after_height,
                    SeigeEditor.has_audio(after_probe),
                    subtitle,
                    "gemini-3.5-flash-lite",
                    "GEMINI_API_KEY",
                    title,
                    caption,
                    music,
                    "after editing",
                )
                self.append_output(
                    f"Gemini after score: {after['score']}/100\n"
                )
                for recommendation in after["recommendations"]:
                    self.append_suggestion(
                        f"Recommendation: {recommendation}\n"
                    )
            except Exception as exc:
                self.append_output(f"After score skipped: {exc}\n")

            self.set_progress(100)
            self.set_status("EDIT READY", "#75D6A5")
            self.append_output(f"Saved: {output_path}\n")
            self.switch_page("OUTPUT")
        except Exception as exc:
            self.append_output(f"Edit error: {exc}\n")
            self.set_status("ERROR", "#E06C75")
        finally:
            self.busy = False

    def get_selected_music(self):
        selection = self.music_choice.get()
        if selection == "No music":
            return None
        path = Path(selection)
        return path if path.is_file() else None

    def refresh_music_library(self):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, self.refresh_music_library)
            return
        values = ["No music"]
        for widget in self.music_list.winfo_children():
            widget.destroy()

        for index, entry in enumerate(self.music_library):
            name = entry.get("name", f"Track {index + 1}")
            path = entry.get("path")
            url = entry.get("url")
            frame = ctk.CTkFrame(
                self.music_list,
                fg_color="#11151B",
                border_width=1,
                border_color="#303746",
                corner_radius=4,
            )
            frame.pack(fill="x", pady=4)
            ctk.CTkLabel(
                frame,
                text=name,
                text_color="#FFFFFF",
                anchor="w",
            ).pack(side="left", padx=12, pady=10, fill="x", expand=True)
            ctk.CTkButton(
                frame,
                text="USE",
                width=70,
                fg_color="#4A5F9B",
                hover_color="#6078C4",
                corner_radius=4,
                command=lambda p=path: self.music_choice.set(p or "No music"),
            ).pack(side="right", padx=8, pady=6)
            if path and Path(path).is_file():
                values.append(str(path))

        self.music_choice.configure(values=values)
        if not values:
            values = ["No music"]
        if self.music_choice.get() not in values:
            self.music_choice.set("No music")

    def add_local_song(self):
        path = filedialog.askopenfilename(
            title="Add song to library",
            filetypes=[
                ("Audio", "*.mp3 *.wav *.m4a *.aac *.ogg *.flac"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        source = Path(path)
        target = MUSIC_DIR / source.name
        counter = 1
        while target.exists():
            target = MUSIC_DIR / f"{source.stem}_{counter}{source.suffix}"
            counter += 1
        import shutil

        shutil.copy2(source, target)
        self.music_library.append(
            {
                "name": source.stem,
                "path": str(target),
                "url": "",
            }
        )
        self.save_music_library()
        self.refresh_music_library()
        self.append_output(f"Added music: {target}\n")

    def add_song_url(self):
        dialog = ctk.CTkInputDialog(
            text="Paste a direct audio URL:",
            title="Add Music URL",
        )
        url = dialog.get_input()
        if not url:
            return

        thread = threading.Thread(
            target=self.download_song_worker,
            args=(url,),
            daemon=True,
        )
        thread.start()

    def download_song_worker(self, url):
        self.set_status("DOWNLOADING MUSIC", "#F2B84B")
        try:
            parsed = urllib.parse.urlparse(url)
            filename = Path(urllib.parse.unquote(parsed.path)).name
            if not filename:
                filename = f"track_{int(time.time())}.mp3"
            target = MUSIC_DIR / filename
            counter = 1
            while target.exists():
                target = MUSIC_DIR / f"{target.stem}_{counter}{target.suffix}"
                counter += 1
            urllib.request.urlretrieve(url, target)
            self.music_library.append(
                {
                    "name": target.stem,
                    "path": str(target),
                    "url": url,
                }
            )
            self.save_music_library()
            self.refresh_music_library()
            self.append_output(f"Downloaded music: {target}\n")
            self.set_status("READY", "#75D6A5")
        except Exception as exc:
            self.append_output(f"Music download error: {exc}\n")
            self.set_status("ERROR", "#E06C75")

    def remove_selected_song(self):
        choice = self.music_choice.get()
        if choice == "No music":
            self.append_output("Select a library track first.\n")
            return
        remaining = []
        for entry in self.music_library:
            if entry.get("path") != choice:
                remaining.append(entry)
        self.music_library = remaining
        self.save_music_library()
        self.refresh_music_library()
        self.append_output(f"Removed from library: {choice}\n")


if __name__ == "__main__":
    app = SiegeStudio()
    app.mainloop()
