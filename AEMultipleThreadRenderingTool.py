import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import ttk
import subprocess
import os
import math
import threading
import shutil
import time
from dataclasses import dataclass


# -----------------------------
# Data Model
# -----------------------------
@dataclass
class RenderJob:
    aerender_path: str
    aep_path: str
    comp_name: str
    start_frame: int
    end_frame: int
    instances: int
    output_path: str

    # Sequence (render output)
    seq_format: str            # "OpenEXR" or "PNG"
    seq_name: str              # base name e.g. "frame" or "beauty"

    # Post (stitch output)
    video_name: str
    frame_rate: str            # "15","24","25","29.97","30","60"
    video_format: str          # "ProRes 4444 (.mov)" / "MP4 H.264 (.mp4)" / "MP4 AV1 (.mp4)"
    output_colorspace: str     # "sRGB" / "Rec.2020 HLG (1000 nits)"
    cleanup_temp: bool

    # Gamma correction (fixed to 2.2 when enabled)
    gamma_enable: bool = False

    # EXR compression placeholders (UI only for now)
    exr_compression: str = "None"
    exr_dwaa_level: float = 45.0


class AERendererTool:
    def __init__(self, root):
        self.root = root
        self.root.title("AE Parallel Render Dashboard V6.9 (FFmpeg Path + Progress + Gamma2.2 Toggle)")

        # ---- Window: open wide + ensure right column visible ----
        self.root.geometry("1300x980")
        self.root.minsize(1200, 860)
        try:
            self.root.state("zoomed")  # Windows maximize
        except Exception:
            pass
        # ---------------------------------------------------------

        self._init_style()

        # runtime
        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        default_ae = r"C:\Program Files\Adobe\Adobe After Effects 2026\Support Files\aerender.exe"
        self.default_aerender = default_ae if os.path.exists(default_ae) else ""
        self.stop_requested = False
        self.active_procs = []
        self.active_ffmpeg_proc = None

        # UI vars
        self.aerender_path = tk.StringVar(value=self.default_aerender)

        # NEW: ffmpeg.exe path (user selectable) default -> C:\home\ffmpeg\ffmpeg.exe
        preferred_ffmpeg = r"C:\home\ffmpeg\ffmpeg.exe"
        fallback_ffmpeg = os.path.join(self.script_dir, "ffmpeg.exe")
        if os.path.exists(preferred_ffmpeg):
            self.ffmpeg_path = tk.StringVar(value=preferred_ffmpeg)
        elif os.path.exists(fallback_ffmpeg):
            self.ffmpeg_path = tk.StringVar(value=fallback_ffmpeg)
        else:
            self.ffmpeg_path = tk.StringVar(value="")

        self.aep_path = tk.StringVar()
        self.comp_name = tk.StringVar(value="Comp 1")
        self.start_frame = tk.IntVar(value=0)
        self.end_frame = tk.IntVar(value=100)
        self.instances = tk.IntVar(value=4)
        self.output_path = tk.StringVar()

        # sequence
        self.seq_format = tk.StringVar(value="OpenEXR")
        self.seq_name = tk.StringVar(value="frame")

        # EXR compression placeholder
        self.exr_compression = tk.StringVar(value="None")
        self.exr_dwaa_level = tk.DoubleVar(value=45.0)

        # post
        self.video_name = tk.StringVar(value="Final_Render")
        self.frame_rate = tk.StringVar(value="30")
        self.video_format = tk.StringVar(value="ProRes 4444 (.mov)")
        self.output_colorspace = tk.StringVar(value="sRGB")
        self.cleanup_temp = tk.BooleanVar(value=False)

        # gamma correction (fixed 2.2)
        self.gamma_enable = tk.BooleanVar(value=False)

        # standalone stitch
        self.stitch_seq_folder = tk.StringVar()
        self.stitch_seq_name = tk.StringVar(value="frame")
        self.stitch_seq_ext = tk.StringVar(value="exr")
        self.stitch_out_name = tk.StringVar(value="Stitched_Output")
        self.stitch_fps = tk.StringVar(value="30")
        self.stitch_format = tk.StringVar(value="ProRes 4444 (.mov)")
        self.stitch_colorspace = tk.StringVar(value="sRGB")
        self.stitch_gamma_enable = tk.BooleanVar(value=False)  # standalone gamma toggle

        # queue
        self.queue = []

        self._build_ui()

        # Optional: if not maximized, resize to requested size after layout
        self.root.update_idletasks()
        req_w = self.root.winfo_reqwidth()
        req_h = self.root.winfo_reqheight()
        if req_w > 0 and req_h > 0:
            w = max(1200, req_w)
            h = max(860, req_h)
            # only apply if not zoomed
            try:
                if self.root.state() != "zoomed":
                    self.root.geometry(f"{w}x{h}")
            except Exception:
                self.root.geometry(f"{w}x{h}")

    # -----------------------------
    # Thread-safe UI helpers
    # -----------------------------
    def ui_info(self, title: str, msg: str):
        self.root.after(0, lambda: messagebox.showinfo(title, msg))

    def ui_warn(self, title: str, msg: str):
        self.root.after(0, lambda: messagebox.showwarning(title, msg))

    def ui_error(self, title: str, msg: str):
        self.root.after(0, lambda: messagebox.showerror(title, msg))

    # -----------------------------
    # Styling
    # -----------------------------
    def _init_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("App.TFrame", background="#0f172a")
        style.configure("Card.TLabelframe", background="#111827", foreground="#e5e7eb",
                        borderwidth=1, relief="solid")
        style.configure("Card.TLabelframe.Label", background="#111827", foreground="#e5e7eb",
                        font=("Segoe UI", 10, "bold"))

        style.configure("TLabel", background="#111827", foreground="#e5e7eb", font=("Segoe UI", 9))
        style.configure("Hint.TLabel", background="#111827", foreground="#9ca3af", font=("Segoe UI", 8))
        style.configure("TEntry", fieldbackground="#0b1220", foreground="#e5e7eb")
        style.configure("TCombobox", fieldbackground="#0b1220", foreground="#e5e7eb")
        style.map("TCombobox", fieldbackground=[("readonly", "#0b1220")])

        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"))
        style.configure("Secondary.TButton", font=("Segoe UI", 9))
        style.configure("Danger.TButton", font=("Segoe UI", 9, "bold"))

        style.configure("Treeview",
                        background="#0b1220",
                        fieldbackground="#0b1220",
                        foreground="#e5e7eb",
                        rowheight=24,
                        borderwidth=0)
        style.configure("Treeview.Heading",
                        background="#111827",
                        foreground="#e5e7eb",
                        font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", "#1f2937")])

    # -----------------------------
    # Header
    # -----------------------------
    def _build_header(self, root):
        header = ttk.Frame(root, style="App.TFrame", padding=(16, 14))
        header.pack(fill="x")

        left = ttk.Frame(header, style="App.TFrame")
        left.pack(side="left", fill="x", expand=True)

        title = tk.Label(left, text="AE Parallel Render Dashboard",
                         bg="#0f172a", fg="#e5e7eb", font=("Segoe UI", 18, "bold"))
        title.pack(anchor="w")

        subtitle = tk.Label(left, text="Queue • Parallel aerender • Auto Stitch • Standalone Stitch • Color Space",
                            bg="#0f172a", fg="#9ca3af", font=("Segoe UI", 9))
        subtitle.pack(anchor="w", pady=(2, 0))

        right = ttk.Frame(header, style="App.TFrame")
        right.pack(side="right", anchor="e")

        self.status_text = tk.StringVar(value="Ready")
        self.status_detail = tk.StringVar(value="")

        self.status_badge = tk.Label(right, textvariable=self.status_text,
                                     bg="#1f2937", fg="#e5e7eb",
                                     font=("Segoe UI", 10, "bold"),
                                     padx=10, pady=6)
        self.status_badge.pack(anchor="e")

        detail = tk.Label(right, textvariable=self.status_detail,
                          bg="#0f172a", fg="#9ca3af", font=("Segoe UI", 9))
        detail.pack(anchor="e", pady=(6, 0))

    def set_status(self, state: str, detail: str = ""):
        self.status_text.set(state)
        self.status_detail.set(detail)
        palette = {
            "Ready": ("#1f2937", "#e5e7eb"),
            "Running": ("#065f46", "#ecfdf5"),
            "Stopping": ("#92400e", "#fffbeb"),
            "Error": ("#7f1d1d", "#fef2f2"),
        }
        bg, fg = palette.get(state, ("#1f2937", "#e5e7eb"))
        self.status_badge.configure(bg=bg, fg=fg)

    # -----------------------------
    # UI Build
    # -----------------------------
    def _build_ui(self):
        root = self.root
        root.configure(background="#0f172a")
        self._build_header(root)

        body = ttk.Frame(root, style="App.TFrame", padding=(16, 12))
        body.pack(fill="both", expand=True)

        left = ttk.Frame(body, style="App.TFrame")
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))
        right = ttk.Frame(body, style="App.TFrame")
        right.pack(side="right", fill="both", expand=True)

        self._card_paths(left)
        self._card_comp_frames(left)
        self._card_render_output(left)
        self._card_post(left)
        self._card_actions(left)
        self._card_standalone_stitch(left)

        self._card_queue(right)
        self._card_progress(right)
        self._card_log(right)

    def _card_paths(self, parent):
        card = ttk.Labelframe(parent, text="STEP 1 • Paths", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        r1 = ttk.Frame(card, style="App.TFrame"); r1.pack(fill="x", pady=(0, 8))
        ttk.Label(r1, text="aerender.exe").pack(side="left")
        ttk.Entry(r1, textvariable=self.aerender_path).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(r1, text="Locate", style="Secondary.TButton", command=self.browse_aerender).pack(side="left")

        ttk.Label(card, text="Tip: Keep aerender path fixed; per-job override is stored in queue item.",
                  style="Hint.TLabel").pack(anchor="w", pady=(2, 0))

        r_ff = ttk.Frame(card, style="App.TFrame"); r_ff.pack(fill="x", pady=(10, 0))
        ttk.Label(r_ff, text="ffmpeg.exe").pack(side="left")
        ttk.Entry(r_ff, textvariable=self.ffmpeg_path).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(r_ff, text="Locate", style="Secondary.TButton", command=self.browse_ffmpeg).pack(side="left")

        ttk.Label(card, text="Default: C:\\home\\ffmpeg\\ffmpeg.exe (fallback: script folder ffmpeg.exe).",
                  style="Hint.TLabel").pack(anchor="w", pady=(2, 0))

        r2 = ttk.Frame(card, style="App.TFrame"); r2.pack(fill="x", pady=(10, 0))
        ttk.Label(r2, text=".aep Project").pack(side="left")
        ttk.Entry(r2, textvariable=self.aep_path).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(r2, text="Browse", style="Secondary.TButton", command=self.browse_aep).pack(side="left")

        r3 = ttk.Frame(card, style="App.TFrame"); r3.pack(fill="x", pady=(10, 0))
        ttk.Label(r3, text="Output Folder").pack(side="left")
        ttk.Entry(r3, textvariable=self.output_path).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(r3, text="Browse", style="Secondary.TButton", command=self.browse_output).pack(side="left")

    def _card_comp_frames(self, parent):
        card = ttk.Labelframe(parent, text="STEP 2 • Comp & Frame Range", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        grid = ttk.Frame(card, style="App.TFrame")
        grid.pack(fill="x")

        ttk.Label(grid, text="Comp Name").grid(row=0, column=0, sticky="w")
        ttk.Entry(grid, textvariable=self.comp_name).grid(row=0, column=1, sticky="we", padx=(8, 0))

        ttk.Label(grid, text="Start").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(grid, textvariable=self.start_frame, width=12).grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(10, 0))

        ttk.Label(grid, text="End").grid(row=1, column=1, sticky="e", padx=(0, 85), pady=(10, 0))
        ttk.Entry(grid, textvariable=self.end_frame, width=12).grid(row=1, column=1, sticky="e", pady=(10, 0))

        ttk.Label(grid, text="Parallel Instances (1–10)").grid(row=2, column=0, sticky="w", pady=(10, 0))

        inst_row = ttk.Frame(grid, style="App.TFrame")
        inst_row.grid(row=2, column=1, sticky="we", padx=(8, 0), pady=(10, 0))

        inst_value = tk.StringVar(value=str(int(round(self.instances.get()))))

        def _on_inst_change(v):
            try:
                iv = int(round(float(v)))
            except Exception:
                iv = int(round(self.instances.get()))
            iv = max(1, min(10, iv))
            self.instances.set(iv)
            inst_value.set(str(iv))

        inst_scale = ttk.Scale(inst_row, from_=1, to=10, orient="horizontal",
                               variable=self.instances, command=_on_inst_change)
        inst_scale.pack(side="left", fill="x", expand=True)

        badge = tk.Label(inst_row, textvariable=inst_value, bg="#1f2937", fg="#e5e7eb",
                         font=("Segoe UI", 10, "bold"), width=3, padx=6, pady=2)
        badge.pack(side="left", padx=(10, 0))

        grid.grid_columnconfigure(1, weight=1)
        ttk.Label(card, text="Note: frame ranges are split evenly per instance.", style="Hint.TLabel").pack(anchor="w", pady=(10, 0))

    def _card_render_output(self, parent):
        card = ttk.Labelframe(parent, text="STEP 3 • Render Output (Image Sequence)", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        row = ttk.Frame(card, style="App.TFrame"); row.pack(fill="x")
        ttk.Label(row, text="Sequence Format").pack(side="left")
        ttk.Combobox(row, textvariable=self.seq_format, state="readonly",
                     values=["OpenEXR", "PNG"], width=12).pack(side="left", padx=(8, 16))

        ttk.Label(row, text="Sequence Base Name").pack(side="left")
        ttk.Entry(row, textvariable=self.seq_name, width=18).pack(side="left", padx=(8, 0), fill="x", expand=True)

        exr_row = ttk.Frame(card, style="App.TFrame"); exr_row.pack(fill="x", pady=(10, 0))
        ttk.Label(exr_row, text="EXR Compression (placeholder)").pack(side="left")
        ttk.Combobox(exr_row, textvariable=self.exr_compression, state="readonly",
                     values=["None", "DWAA", "ZIP"], width=10).pack(side="left", padx=(8, 16))
        ttk.Label(exr_row, text="DWAA Level").pack(side="left")
        ttk.Entry(exr_row, textvariable=self.exr_dwaa_level, width=8).pack(side="left", padx=(8, 0))

        ttk.Label(card, text="EXR compression requires AE Output Module template wiring (to be connected later).",
                  style="Hint.TLabel").pack(anchor="w", pady=(8, 0))

    def _card_post(self, parent):
        card = ttk.Labelframe(parent, text="STEP 4 • Post (Auto Stitch)", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        top = ttk.Frame(card, style="App.TFrame"); top.pack(fill="x")
        ttk.Label(top, text="Video Name").pack(side="left")
        ttk.Entry(top, textvariable=self.video_name, width=18).pack(side="left", padx=(8, 16), fill="x", expand=True)

        ttk.Label(top, text="FPS").pack(side="left")
        ttk.Combobox(top, textvariable=self.frame_rate, state="readonly",
                     values=["15", "24", "25", "29.97", "30", "60"], width=7).pack(side="left", padx=(8, 16))

        ttk.Label(top, text="Format").pack(side="left")
        ttk.Combobox(top, textvariable=self.video_format, state="readonly",
                     values=["ProRes 4444 (.mov)", "MP4 H.264 (.mp4)", "MP4 AV1 (.mp4)"], width=16).pack(side="left", padx=(8, 0))

        row2 = ttk.Frame(card, style="App.TFrame"); row2.pack(fill="x", pady=(10, 0))
        ttk.Label(row2, text="Output Color Space").pack(side="left")
        ttk.Combobox(row2, textvariable=self.output_colorspace, state="readonly",
                     values=["sRGB", "Rec.2020 HLG (1000 nits)"], width=22).pack(side="left", padx=(8, 16))
        ttk.Checkbutton(row2, text="Delete temp frames after success", variable=self.cleanup_temp).pack(side="left")

        g_row = ttk.Frame(card, style="App.TFrame"); g_row.pack(fill="x", pady=(10, 0))
        ttk.Checkbutton(
            g_row,
            text="Apply Gamma 2.2 correction (Turn OFF if video is too bright)",
            variable=self.gamma_enable
        ).pack(side="left")

        ttk.Label(card, text="AV1 Fix: temp file must end with .mp4 (use *.tmp.mp4) so FFmpeg can select mp4 muxer.",
                  style="Hint.TLabel").pack(anchor="w", pady=(8, 0))

    def _card_actions(self, parent):
        card = ttk.Labelframe(parent, text="STEP 5 • Queue Actions", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        row = ttk.Frame(card, style="App.TFrame"); row.pack(fill="x")
        ttk.Button(row, text="➕ Add Current Settings to Queue", style="Primary.TButton",
                   command=self.add_to_queue).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="▶ Run Queue", style="Primary.TButton", command=self.run_queue).pack(side="left", padx=(10, 0))
        ttk.Button(row, text="■ Stop", style="Danger.TButton", command=self.stop_queue).pack(side="left", padx=(10, 0))

        ttk.Label(card, text="Queue runs sequentially; each job renders in parallel instances.", style="Hint.TLabel").pack(anchor="w", pady=(10, 0))

    def _card_standalone_stitch(self, parent):
        card = ttk.Labelframe(parent, text="Standalone Stitch (No Render)", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        r1 = ttk.Frame(card, style="App.TFrame"); r1.pack(fill="x")
        ttk.Label(r1, text="Sequence Folder").pack(side="left")
        ttk.Entry(r1, textvariable=self.stitch_seq_folder).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(r1, text="Browse", style="Secondary.TButton", command=self.browse_stitch_folder).pack(side="left")

        r2 = ttk.Frame(card, style="App.TFrame"); r2.pack(fill="x", pady=(10, 0))
        ttk.Label(r2, text="Base Name").pack(side="left")
        ttk.Entry(r2, textvariable=self.stitch_seq_name, width=14).pack(side="left", padx=(8, 16))

        ttk.Label(r2, text="Ext").pack(side="left")
        ttk.Combobox(r2, textvariable=self.stitch_seq_ext, state="readonly",
                     values=["exr", "png"], width=6).pack(side="left", padx=(8, 16))

        ttk.Label(r2, text="FPS").pack(side="left")
        ttk.Combobox(r2, textvariable=self.stitch_fps, state="readonly",
                     values=["15", "24", "25", "29.97", "30", "60"], width=7).pack(side="left", padx=(8, 16))

        ttk.Label(r2, text="Format").pack(side="left")
        ttk.Combobox(r2, textvariable=self.stitch_format, state="readonly",
                     values=["ProRes 4444 (.mov)", "MP4 H.264 (.mp4)", "MP4 AV1 (.mp4)"], width=16).pack(side="left", padx=(8, 0))

        r3 = ttk.Frame(card, style="App.TFrame"); r3.pack(fill="x", pady=(10, 0))
        ttk.Label(r3, text="Output Name").pack(side="left")
        ttk.Entry(r3, textvariable=self.stitch_out_name).pack(side="left", fill="x", expand=True, padx=(8, 16))

        ttk.Label(r3, text="Output Color Space").pack(side="left")
        ttk.Combobox(r3, textvariable=self.stitch_colorspace, state="readonly",
                     values=["sRGB", "Rec.2020 HLG (1000 nits)"], width=22).pack(side="left", padx=(8, 0))

        r4 = ttk.Frame(card, style="App.TFrame"); r4.pack(fill="x", pady=(10, 0))
        ttk.Checkbutton(
            r4,
            text="Apply Gamma 2.2 correction (Turn OFF if video is too bright)",
            variable=self.stitch_gamma_enable
        ).pack(side="left")

        ttk.Button(card, text="🎬 Stitch Now", style="Primary.TButton",
                   command=self.stitch_existing_sequence).pack(fill="x", pady=(12, 0))

    def _card_queue(self, parent):
        card = ttk.Labelframe(parent, text="Queue", style="Card.TLabelframe", padding=12)
        card.pack(fill="both", expand=True, pady=(0, 10))

        cols = ("aep", "comp", "range", "seq", "cs", "out")
        self.tree = ttk.Treeview(card, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("aep", text="AEP")
        self.tree.heading("comp", text="Comp")
        self.tree.heading("range", text="Frames")
        self.tree.heading("seq", text="Seq")
        self.tree.heading("cs", text="Color")
        self.tree.heading("out", text="Output")

        self.tree.column("aep", width=160, anchor="w")
        self.tree.column("comp", width=110, anchor="w")
        self.tree.column("range", width=90, anchor="center")
        self.tree.column("seq", width=60, anchor="center")
        self.tree.column("cs", width=160, anchor="w")
        self.tree.column("out", width=140, anchor="w")
        self.tree.pack(fill="both", expand=True)

        btnrow = ttk.Frame(card, style="App.TFrame"); btnrow.pack(fill="x", pady=(10, 0))
        ttk.Button(btnrow, text="Remove Selected", style="Secondary.TButton", command=self.remove_selected).pack(side="left")
        ttk.Button(btnrow, text="Clear Queue", style="Secondary.TButton", command=self.clear_queue).pack(side="left", padx=(10, 0))

    def _card_progress(self, parent):
        card = ttk.Labelframe(parent, text="Stitch Progress (FFmpeg)", style="Card.TLabelframe", padding=12)
        card.pack(fill="x", pady=(0, 10))

        self.stitch_prog_text = tk.StringVar(value="Idle.")
        self.stitch_prog_detail = tk.StringVar(value="")

        top = ttk.Frame(card, style="App.TFrame"); top.pack(fill="x")
        ttk.Label(top, textvariable=self.stitch_prog_text).pack(side="left", anchor="w")
        ttk.Label(top, textvariable=self.stitch_prog_detail, style="Hint.TLabel").pack(side="right", anchor="e")

        self.stitch_bar = ttk.Progressbar(card, orient="horizontal", mode="determinate")
        self.stitch_bar.pack(fill="x", pady=(10, 0))
        self._set_stitch_progress_ui(0, 100, "", 0, force_idle=True)

    def _card_log(self, parent):
        card = ttk.Labelframe(parent, text="Log", style="Card.TLabelframe", padding=12)
        card.pack(fill="both", expand=True)

        self.log = tk.Text(card, height=14, bg="#0b1220", fg="#e5e7eb",
                           insertbackground="#e5e7eb", relief="flat",
                           font=("Consolas", 9))
        self.log.pack(fill="both", expand=True)
        self._log_line("Ready.")

    # -----------------------------
    # Logging / paths
    # -----------------------------
    def _log_line(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.log.insert("end", f"[{ts}] {msg}\n")
        self.log.see("end")

    def _ffmpeg_path(self):
        p = (self.ffmpeg_path.get() or "").strip()
        if p:
            return p
        return os.path.join(self.script_dir, "ffmpeg.exe")

    def browse_aerender(self):
        p = filedialog.askopenfilename(title="Locate aerender.exe", filetypes=[("Executable", "*.exe"), ("All", "*.*")])
        if p:
            self.aerender_path.set(p)

    def browse_ffmpeg(self):
        p = filedialog.askopenfilename(title="Locate ffmpeg.exe", filetypes=[("Executable", "*.exe"), ("All", "*.*")])
        if p:
            self.ffmpeg_path.set(p)

    def browse_aep(self):
        p = filedialog.askopenfilename(title="Select .aep", filetypes=[("After Effects Project", "*.aep")])
        if p:
            self.aep_path.set(p)

    def browse_output(self):
        p = filedialog.askdirectory(title="Select Output Folder")
        if p:
            self.output_path.set(p)

    def browse_stitch_folder(self):
        p = filedialog.askdirectory(title="Select Sequence Folder")
        if p:
            self.stitch_seq_folder.set(p)

    # -----------------------------
    # Progress UI updater (thread-safe)
    # -----------------------------
    def _set_stitch_progress_ui(self, frame: int, total: int, speed: str, out_time_ms: int, force_idle: bool = False):
        if total <= 0:
            total = 1
        frame = max(0, min(frame, total))

        if force_idle:
            self.stitch_prog_text.set("Idle.")
            self.stitch_prog_detail.set("")
            self.stitch_bar.configure(maximum=100)
            self.stitch_bar["value"] = 0
            return

        pct = (frame / total) * 100.0
        self.stitch_bar.configure(maximum=total)
        self.stitch_bar["value"] = frame

        sec = max(0.0, out_time_ms / 1_000_000.0)
        mm = int(sec // 60)
        ss = int(sec % 60)

        self.stitch_prog_text.set(f"Encoding… {pct:5.1f}%   ({frame}/{total} frames)")
        self.stitch_prog_detail.set(f"speed {speed or '?'}   time {mm:02d}:{ss:02d}")

    def _stitch_progress(self, frame: int, total: int, speed: str, out_time_ms: int):
        self.root.after(0, lambda: self._set_stitch_progress_ui(frame, total, speed, out_time_ms, force_idle=False))

    def _stitch_progress_idle(self):
        self.root.after(0, lambda: self._set_stitch_progress_ui(0, 100, "", 0, force_idle=True))

    # -----------------------------
    # AV1-only helper: detect encoder availability
    # -----------------------------
    def ffmpeg_has_encoder(self, ffmpeg_exe: str, encoder_name: str) -> bool:
        try:
            res = subprocess.run(
                [ffmpeg_exe, "-hide_banner", "-encoders"],
                capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
            if res.returncode != 0:
                return False
            return encoder_name in (res.stdout or "")
        except Exception:
            return False

    # -----------------------------
    # validate output file
    # -----------------------------
    def is_valid_output_file(self, path: str, min_bytes: int = 1024 * 256) -> bool:
        try:
            return os.path.exists(path) and os.path.getsize(path) >= min_bytes
        except Exception:
            return False

    # -----------------------------
    # Color pipeline builder (Gamma = fixed 2.2 when enabled)
    # -----------------------------
    def build_colorspace_pipeline(self, output_cs: str, input_kind: str, for_codec: str, av1_10bit: bool = True, gamma_enable: bool = False):
        vf = []
        tags = []

        if for_codec == "h264":
            codec_tail = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"
        elif for_codec == "av1":
            if av1_10bit:
                codec_tail = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p10le"
            else:
                codec_tail = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"
        else:
            codec_tail = "format=yuv444p10le"

        def add_gamma_22():
            if gamma_enable:
                # match your old stable behavior
                vf.append("eq=gamma=2.2")

        if output_cs == "sRGB":
            if input_kind == "linear_rgb":
                vf.append("zscale=primariesin=bt709:transferin=linear:primaries=bt709:transfer=iec61966-2-1")
            else:
                vf.append("zscale=primariesin=bt709:transferin=iec61966-2-1:primaries=bt709:transfer=iec61966-2-1")

            add_gamma_22()
            vf.append(codec_tail)
            tags = ["-color_primaries", "bt709", "-color_trc", "iec61966-2-1", "-colorspace", "bt709"]
            return vf, tags

        # Rec.2020 HLG
        if input_kind == "linear_rgb":
            vf.append("zscale=primariesin=bt709:transferin=linear:primaries=bt2020:transfer=arib-std-b67:npl=1000")
        else:
            vf.append("zscale=primariesin=bt709:transferin=iec61966-2-1:primaries=bt2020:transfer=arib-std-b67:npl=1000")

        add_gamma_22()
        vf.append(codec_tail)
        tags = ["-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc"]
        return vf, tags

    # -----------------------------
    # Queue ops
    # -----------------------------
    def add_to_queue(self):
        if not self._validate_current_inputs():
            return
        job = self._make_job_from_ui()
        self.queue.append(job)
        self._refresh_queue_view()
        self._log_line(f"Queued: {os.path.basename(job.aep_path)} | {job.comp_name} | {job.start_frame}-{job.end_frame} | {job.seq_format} | {job.output_colorspace} | Gamma2.2={job.gamma_enable}")
        messagebox.showinfo("Added", "Current settings added to queue.")

    def _refresh_queue_view(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for idx, job in enumerate(self.queue, start=1):
            aep = os.path.basename(job.aep_path)
            comp = job.comp_name
            fr = f"{job.start_frame}-{job.end_frame}"
            seq = "EXR" if job.seq_format == "OpenEXR" else "PNG"
            cs = "sRGB" if job.output_colorspace == "sRGB" else "Rec.2020 HLG"
            out = os.path.basename(job.output_path)
            self.tree.insert("", "end", iid=str(idx-1), values=(aep, comp, fr, seq, cs, out))

    def remove_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        i = int(sel[0])
        job = self.queue[i]
        del self.queue[i]
        self._refresh_queue_view()
        self._log_line(f"Removed: {os.path.basename(job.aep_path)}")

    def clear_queue(self):
        self.queue.clear()
        self._refresh_queue_view()
        self._log_line("Queue cleared.")

    # -----------------------------
    # Validation / job building
    # -----------------------------
    def _validate_current_inputs(self) -> bool:
        if not self.aerender_path.get() or not os.path.exists(self.aerender_path.get()):
            messagebox.showerror("Missing", "Please locate aerender.exe.")
            return False

        ff = self._ffmpeg_path()
        if not ff or not os.path.exists(ff):
            messagebox.showerror("Missing", "Please locate ffmpeg.exe (or put it in the script folder).")
            return False

        if not self.aep_path.get() or not os.path.exists(self.aep_path.get()):
            messagebox.showerror("Missing", "Please select a valid .aep file.")
            return False
        if not self.output_path.get() or not os.path.isdir(self.output_path.get()):
            messagebox.showerror("Missing", "Please select a valid output folder.")
            return False
        if self.end_frame.get() < self.start_frame.get():
            messagebox.showerror("Invalid Range", "End frame must be >= start frame.")
            return False
        if not self.seq_name.get().strip():
            messagebox.showerror("Missing", "Sequence base name cannot be empty.")
            return False
        return True

    def _make_job_from_ui(self) -> RenderJob:
        return RenderJob(
            aerender_path=self.aerender_path.get(),
            aep_path=self.aep_path.get(),
            comp_name=self.comp_name.get(),
            start_frame=int(self.start_frame.get()),
            end_frame=int(self.end_frame.get()),
            instances=int(self.instances.get()),
            output_path=self.output_path.get(),
            seq_format=self.seq_format.get(),
            seq_name=self.seq_name.get().strip(),
            video_name=self.video_name.get().strip() or "Final_Render",
            frame_rate=self.frame_rate.get(),
            video_format=self.video_format.get(),
            output_colorspace=self.output_colorspace.get(),
            cleanup_temp=bool(self.cleanup_temp.get()),
            gamma_enable=bool(self.gamma_enable.get()),
            exr_compression=self.exr_compression.get(),
            exr_dwaa_level=float(self.exr_dwaa_level.get()),
        )

    # -----------------------------
    # Run/Stop
    # -----------------------------
    def run_queue(self):
        if not self.queue:
            messagebox.showwarning("Empty Queue", "Queue is empty. Add at least one job.")
            return
        if not os.path.exists(self._ffmpeg_path()):
            messagebox.showerror("Error", "ffmpeg.exe not found (check the path).")
            return

        self.stop_requested = False
        self._stitch_progress_idle()
        self.set_status("Running", f"Job 1/{len(self.queue)}")
        threading.Thread(target=self._run_queue_worker, daemon=True).start()
        self._log_line("Queue started.")

    def stop_queue(self):
        self.stop_requested = True
        self.set_status("Stopping", "Terminating processes…")
        self._log_line("Stop requested. Terminating active processes...")

        for p in list(self.active_procs):
            try:
                p.terminate()
            except Exception:
                pass
        self.active_procs.clear()

        try:
            if self.active_ffmpeg_proc:
                self.active_ffmpeg_proc.terminate()
        except Exception:
            pass

    def _run_queue_worker(self):
        ffmpeg_exe = self._ffmpeg_path()
        for idx, job in enumerate(self.queue):
            if self.stop_requested:
                self._log_line("Queue stopped.")
                self.set_status("Ready", "Stopped")
                self._stitch_progress_idle()
                return

            self.set_status("Running", f"Job {idx+1}/{len(self.queue)}")
            self._log_line(f"--- Job {idx+1}/{len(self.queue)}: {os.path.basename(job.aep_path)} ---")

            ok = self._run_one_job(job, ffmpeg_exe)
            if not ok:
                self._log_line("Job failed (continuing to next job).")
            else:
                self._log_line("Job finished successfully.")

        self._log_line("All queue jobs finished.")
        self.set_status("Ready", "All jobs finished")
        self._stitch_progress_idle()
        self.ui_info("Done", "Queue finished.")

    # -----------------------------
    # Render + Stitch
    # -----------------------------
    def _run_one_job(self, job: RenderJob, ffmpeg_exe: str) -> bool:
        try:
            procs = self._run_render_core(job)
            if not procs:
                self._log_line("No processes started.")
                self.set_status("Error", "No processes started")
                return False

            for p in procs:
                if self.stop_requested:
                    return False
                p.wait()

            ok = self._stitch_video(job, ffmpeg_exe)
            if not ok:
                self.set_status("Error", "Stitch failed (see log)")
            return ok

        except Exception as e:
            self._log_line(f"ERROR: {e}")
            self.set_status("Error", str(e))
            return False

    def _run_render_core(self, job: RenderJob):
        ae_exe = os.path.normpath(job.aerender_path)
        ts, te = job.start_frame, job.end_frame
        num = max(1, min(10, job.instances))
        f_per_inst = math.ceil((te - ts + 1) / num)

        ext = "exr" if job.seq_format == "OpenEXR" else "png"
        out_pattern = f"{job.seq_name}_[#####].{ext}"

        procs = []
        self.active_procs = []

        aep = os.path.normpath(job.aep_path)

        for i in range(num):
            s = ts + (i * f_per_inst)
            e = min(s + f_per_inst - 1, te)
            if s > te:
                break

            sub = os.path.join(job.output_path, f"part_{i}")
            os.makedirs(sub, exist_ok=True)
            out_path = os.path.normpath(os.path.join(sub, out_pattern))

            cmd = [
                ae_exe,
                "-project", aep,
                "-comp", job.comp_name,
                "-s", str(s),
                "-e", str(e),
                "-output", out_path
            ]

            self._log_line(f"Spawn aerender [{i}] frames {s}-{e}")
            self._log_line("CMD: " + " ".join(cmd))

            p = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE)
            procs.append(p)
            self.active_procs.append(p)

        return procs

    # -----------------------------
    # FFmpeg runner with progress bar (key=value stream)
    # -----------------------------
    def _run_ffmpeg_with_progress(self, cmd, total_frames: int):
        total_frames = max(1, int(total_frames))
        self._stitch_progress(0, total_frames, "", 0)

        p = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1
        )
        self.active_ffmpeg_proc = p

        stderr_lines = []

        def drain_stderr():
            try:
                for line in p.stderr:
                    stderr_lines.append(line)
            except Exception:
                pass

        t_err = threading.Thread(target=drain_stderr, daemon=True)
        t_err.start()

        frame = 0
        speed = ""
        out_time_ms = 0

        try:
            for line in p.stdout:
                if self.stop_requested:
                    try:
                        p.terminate()
                    except Exception:
                        pass
                    break

                line = (line or "").strip()
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)

                if k == "frame":
                    try:
                        frame = int(v)
                    except Exception:
                        pass
                elif k == "speed":
                    speed = v
                elif k == "out_time_ms":
                    try:
                        out_time_ms = int(v)
                    except Exception:
                        pass
                elif k == "progress":
                    if v == "continue":
                        self._stitch_progress(frame, total_frames, speed, out_time_ms)
                    elif v == "end":
                        self._stitch_progress(total_frames, total_frames, speed, out_time_ms)
                        break
        finally:
            rc = p.wait()
            try:
                t_err.join(timeout=0.2)
            except Exception:
                pass
            self.active_ffmpeg_proc = None

        return rc, "".join(stderr_lines)

    # -----------------------------
    # Stitch (with progress bar + popup)
    # -----------------------------
    def _stitch_video(self, job: RenderJob, ffmpeg_exe: str) -> bool:
        ffmpeg_exe = os.path.normpath(ffmpeg_exe)
        base = job.output_path
        temp = os.path.join(base, "_final_sequence_temp")
        os.makedirs(temp, exist_ok=True)

        ext = "exr" if job.seq_format == "OpenEXR" else "png"
        base_name = job.seq_name

        try:
            indices = []
            # collect from part folders -> temp
            for i in range(job.instances):
                p_dir = os.path.join(base, f"part_{i}")
                if os.path.exists(p_dir):
                    for f in os.listdir(p_dir):
                        if f.lower().endswith(f".{ext}") and f.startswith(base_name + "_"):
                            n = "".join(filter(str.isdigit, f))
                            if n:
                                indices.append(int(n))
                            shutil.move(os.path.join(p_dir, f), os.path.join(temp, f))

            # if no indices collected from parts, try temp directly
            if not indices:
                for f in os.listdir(temp):
                    if f.lower().endswith(f".{ext}") and f.startswith(base_name + "_"):
                        n = "".join(filter(str.isdigit, f))
                        if n:
                            indices.append(int(n))

            if not indices:
                self._log_line("No frames found to stitch.")
                return False

            start_num = min(indices)

            fmt = job.video_format

            if "MP4 H.264" in fmt:
                out_ext = ".mp4"
                codec = "h264"
                v_params = ["-c:v", "libx264", "-crf", "18", "-preset", "slow"]

            elif "MP4 AV1" in fmt:
                out_ext = ".mp4"
                codec = "av1"
                if self.ffmpeg_has_encoder(ffmpeg_exe, "libsvtav1"):
                    v_params = ["-c:v", "libsvtav1", "-crf", "28", "-preset", "8"]
                else:
                    v_params = ["-c:v", "libaom-av1", "-crf", "28", "-b:v", "0",
                                "-cpu-used", "6", "-row-mt", "1"]
                v_params += ["-movflags", "+faststart"]

            else:
                out_ext = ".mov"
                codec = "prores"
                v_params = ["-c:v", "prores_ks", "-profile:v", "4"]

            input_kind = "linear_rgb" if ext == "exr" else "srgb_rgb"

            final_out = os.path.normpath(os.path.join(base, f"{job.video_name}{out_ext}"))
            input_pattern = os.path.normpath(os.path.join(temp, f"{base_name}_%05d.{ext}"))

            total_frames = max(1, int(job.end_frame - job.start_frame + 1))

            # AV1: try 10-bit first then 8-bit fallback
            attempts = [True] if codec != "av1" else [True, False]
            last_stderr = ""

            for av1_10bit in attempts:
                vf_filters, color_tags = self.build_colorspace_pipeline(
                    job.output_colorspace, input_kind, codec,
                    av1_10bit=av1_10bit,
                    gamma_enable=job.gamma_enable
                )

                out_path_this_try = final_out
                extra_mux_args = []

                # ----- AV1 FIX: unique tmp name + force mp4 muxer -----
                if codec == "av1":
                    tmp_out = final_out[:-4] + f".tmp_{'10b' if av1_10bit else '8b'}.mp4"
                    out_path_this_try = tmp_out
                    extra_mux_args = ["-f", "mp4"]
                    try:
                        if os.path.exists(tmp_out):
                            os.remove(tmp_out)
                    except Exception:
                        pass
                # ------------------------------------------------------

                cmd = [
                    ffmpeg_exe, "-y",
                    "-nostats",
                    "-progress", "pipe:1",
                    "-start_number", str(start_num),
                    "-framerate", str(job.frame_rate),
                    "-i", input_pattern,
                    "-vf", ",".join(vf_filters),
                ] + v_params + color_tags + extra_mux_args + [out_path_this_try]

                self._log_line("FFmpeg: " + " ".join(cmd))
                self._stitch_progress(0, total_frames, "", 0)

                rc, stderr_text = self._run_ffmpeg_with_progress(cmd, total_frames)

                if rc == 0:
                    if codec == "av1":
                        if self.is_valid_output_file(out_path_this_try, min_bytes=8 * 1024):
                            # promote tmp -> final
                            try:
                                if os.path.exists(final_out):
                                    os.remove(final_out)
                            except Exception:
                                pass
                            try:
                                os.replace(out_path_this_try, final_out)
                            except Exception:
                                shutil.move(out_path_this_try, final_out)

                            self._log_line(f"Stitch OK: {final_out} (AV1_10bit={av1_10bit})")
                            if job.cleanup_temp:
                                shutil.rmtree(temp, ignore_errors=True)
                                self._log_line("Temp frames cleaned.")
                            self.ui_info("Stitch Complete", f"Video saved:\n{final_out}")
                            return True

                        last_stderr = (stderr_text or "") + "\n[AV1] Output too small (likely header-only)."
                        self._log_line(f"AV1 produced tiny mp4 (10bit={av1_10bit}). Retrying fallback...")
                        continue

                    # non-AV1
                    if self.is_valid_output_file(final_out, min_bytes=1024 * 64):
                        self._log_line(f"Stitch OK: {final_out}")
                        if job.cleanup_temp:
                            shutil.rmtree(temp, ignore_errors=True)
                            self._log_line("Temp frames cleaned.")
                        self.ui_info("Stitch Complete", f"Video saved:\n{final_out}")
                        return True

                    last_stderr = (stderr_text or "") + "\n[Non-AV1] Output file too small."
                else:
                    last_stderr = stderr_text or "Unknown error"

                if codec == "av1":
                    self._log_line(f"AV1 attempt failed (10bit={av1_10bit}). stderr:\n{last_stderr}")
                    continue

                break

            self._log_line("FFmpeg ERROR:\n" + (last_stderr or "Unknown error"))
            return False

        except Exception as e:
            self._log_line(f"Stitch exception: {e}")
            return False

    # -----------------------------
    # Standalone stitch (with progress + popup)
    # -----------------------------
    def stitch_existing_sequence(self):
        ffmpeg_exe = os.path.normpath(self._ffmpeg_path())
        if not os.path.exists(ffmpeg_exe):
            messagebox.showerror("Error", "ffmpeg.exe not found (check the path).")
            return

        folder = self.stitch_seq_folder.get()
        if not folder or not os.path.isdir(folder):
            messagebox.showerror("Missing", "Select a valid sequence folder.")
            return

        base_name = self.stitch_seq_name.get().strip()
        if not base_name:
            messagebox.showerror("Missing", "Base name cannot be empty.")
            return

        ext = self.stitch_seq_ext.get().strip().lower()
        fps = self.stitch_fps.get()
        fmt = self.stitch_format.get()
        out_name = self.stitch_out_name.get().strip() or "Stitched_Output"
        out_cs = self.stitch_colorspace.get()
        gamma_on = bool(self.stitch_gamma_enable.get())

        indices = []
        for f in os.listdir(folder):
            if f.lower().endswith(f".{ext}") and f.startswith(base_name + "_"):
                n = "".join(filter(str.isdigit, f))
                if n:
                    indices.append(int(n))

        if not indices:
            messagebox.showerror("No Frames", f"No frames matching {base_name}_%05d.{ext} found in folder.")
            return

        start_num = min(indices)
        end_num = max(indices)
        total_frames = max(1, int(end_num - start_num + 1))

        if "MP4 H.264" in fmt:
            out_ext = ".mp4"
            codec = "h264"
            v_params = ["-c:v", "libx264", "-crf", "18", "-preset", "slow"]

        elif "MP4 AV1" in fmt:
            out_ext = ".mp4"
            codec = "av1"
            if self.ffmpeg_has_encoder(ffmpeg_exe, "libsvtav1"):
                v_params = ["-c:v", "libsvtav1", "-crf", "28", "-preset", "8"]
            else:
                v_params = ["-c:v", "libaom-av1", "-crf", "28", "-b:v", "0",
                            "-cpu-used", "6", "-row-mt", "1"]
            v_params += ["-movflags", "+faststart"]

        else:
            out_ext = ".mov"
            codec = "prores"
            v_params = ["-c:v", "prores_ks", "-profile:v", "4"]

        input_kind = "linear_rgb" if ext == "exr" else "srgb_rgb"

        final_out = os.path.normpath(os.path.join(folder, f"{out_name}{out_ext}"))
        input_pattern = os.path.normpath(os.path.join(folder, f"{base_name}_%05d.{ext}"))

        attempts = [True] if codec != "av1" else [True, False]
        last_stderr = ""

        for av1_10bit in attempts:
            vf_filters, color_tags = self.build_colorspace_pipeline(
                out_cs, input_kind, codec, av1_10bit=av1_10bit, gamma_enable=gamma_on
            )

            out_path_this_try = final_out
            extra_mux_args = []

            if codec == "av1":
                tmp_out = final_out[:-4] + f".tmp_{'10b' if av1_10bit else '8b'}.mp4"
                out_path_this_try = tmp_out
                extra_mux_args = ["-f", "mp4"]
                try:
                    if os.path.exists(tmp_out):
                        os.remove(tmp_out)
                except Exception:
                    pass

            cmd = [
                ffmpeg_exe, "-y",
                "-nostats",
                "-progress", "pipe:1",
                "-start_number", str(start_num),
                "-framerate", str(fps),
                "-i", input_pattern,
                "-vf", ",".join(vf_filters),
            ] + v_params + color_tags + extra_mux_args + [out_path_this_try]

            self._log_line("Standalone FFmpeg: " + " ".join(cmd))
            self._stitch_progress(0, total_frames, "", 0)

            rc, stderr_text = self._run_ffmpeg_with_progress(cmd, total_frames)

            if rc == 0:
                if codec == "av1":
                    if self.is_valid_output_file(out_path_this_try, min_bytes=8 * 1024):
                        # promote tmp -> final
                        try:
                            if os.path.exists(final_out):
                                os.remove(final_out)
                        except Exception:
                            pass
                        try:
                            os.replace(out_path_this_try, final_out)
                        except Exception:
                            shutil.move(out_path_this_try, final_out)

                        self._log_line(f"Standalone stitch OK: {final_out} (AV1_10bit={av1_10bit})")
                        self.ui_info("Complete", f"Stitch finished:\n{final_out}")
                        return

                    last_stderr = (stderr_text or "") + "\n[AV1] Output too small (likely header-only)."
                    self._log_line(f"Standalone AV1 produced tiny mp4 (10bit={av1_10bit}). Retrying fallback...")
                    continue

                if self.is_valid_output_file(final_out, min_bytes=1024 * 64):
                    self._log_line(f"Standalone stitch OK: {final_out}")
                    self.ui_info("Complete", f"Stitch finished:\n{final_out}")
                    return

                last_stderr = (stderr_text or "") + "\n[Non-AV1] Output file too small."
            else:
                last_stderr = stderr_text or "Unknown error"

            if codec == "av1":
                self._log_line(f"Standalone AV1 attempt failed (10bit={av1_10bit}). stderr:\n{last_stderr}")
                continue

            break

        self._log_line("Standalone FFmpeg ERROR:\n" + (last_stderr or "Unknown error"))
        messagebox.showerror("FFmpeg Error", last_stderr or "Unknown error")

    # -----------------------------
    # Entry points
    # -----------------------------
    def add_to_queue(self):
        if not self._validate_current_inputs():
            return
        job = self._make_job_from_ui()
        self.queue.append(job)
        self._refresh_queue_view()
        self._log_line(f"Queued: {os.path.basename(job.aep_path)} | {job.comp_name} | {job.start_frame}-{job.end_frame} | {job.seq_format} | {job.output_colorspace}")
        messagebox.showinfo("Added", "Current settings added to queue.")


if __name__ == "__main__":
    root = tk.Tk()
    app = AERendererTool(root)
    root.mainloop()