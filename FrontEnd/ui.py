import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path


class UIMixin:
    def build_ui(self):
        ttk.Style(self).configure("TButton", padding=(10, 6))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        upper = tk.Frame(self, bg=self.BG)
        upper.grid(row=0, column=0, sticky="nsew")
        upper.columnconfigure(0, weight=1)
        upper.rowconfigure(0, weight=1)
        self.stage = tk.Canvas(upper, bg="white", highlightthickness=0)
        self.stage.grid(row=0, column=0, sticky="nsew")
        self.stage.bind("<Configure>", self.draw_stage)
        self.preview = tk.Canvas(self.stage, width=220, height=155,
            bg="#edf1f6", highlightbackground=self.BORDER, highlightthickness=1)
        self.preview.place(relx=1, x=-18, y=18, anchor="ne")
        self.preview.bind("<Configure>", self.preview_resized)

        sidebar = tk.Frame(upper, bg=self.BG, width=205,
            highlightbackground=self.BORDER, highlightthickness=1)
        sidebar.grid(row=0, column=1, sticky="ns")
        sidebar.grid_propagate(False)

        self.code_var = tk.StringVar(value="----")
        self.conn_var = tk.StringVar(value="Connecting to server...")
        self.ping_var = tk.StringVar(value="Ping: --")
        self.code_entry = tk.StringVar()
        self.transfer_var = tk.StringVar(value="")
        self.received_var = tk.StringVar(value="Received: nothing yet")
        
        tk.Frame(sidebar, height=1, bg=self.BORDER).pack(fill="x", padx=16, pady=8)
        tk.Label(sidebar, text="Live expression", bg=self.BG, fg=self.INK, font=("Arial", 11)).pack()
        self.local_expr_var = tk.StringVar(value="You: --")
        self.remote_expr_var = tk.StringVar(value="Partner: --")
        tk.Label(sidebar, textvariable=self.local_expr_var, bg=self.BG, fg=self.MUTED, font=("Consolas", 10)).pack()
        tk.Label(sidebar, textvariable=self.remote_expr_var, bg=self.BG, fg=self.MUTED, font=("Consolas", 10)).pack()

        tk.Label(sidebar, text="Your code", bg=self.BG, fg=self.MUTED).pack(pady=(10, 0))
        tk.Label(sidebar, textvariable=self.code_var, bg=self.BG, fg=self.INK,
                 font=("Consolas", 20, "bold")).pack()
        tk.Label(sidebar, textvariable=self.conn_var, bg=self.BG, fg=self.INK,
                 font=("Arial", 11), wraplength=175).pack(pady=(6, 3))
        tk.Entry(sidebar, textvariable=self.code_entry, justify="center",
                 width=12).pack(pady=3)
        self.connect_button = ttk.Button(sidebar, text="Connect",
                                         command=self.connect_clicked)
        self.connect_button.pack()
        tk.Label(sidebar, textvariable=self.ping_var, bg=self.BG, fg=self.INK,
                 font=("Arial", 13)).pack(pady=6)
        tk.Frame(sidebar, height=1, bg=self.BORDER).pack(fill="x", padx=16, pady=8)
        tk.Label(sidebar, text="Selected recording", bg=self.BG, fg=self.INK,
                 font=("Arial", 11)).pack()
        self.file_label = tk.Label(sidebar, text="No recording selected", bg="white",
                                   fg=self.INK, wraplength=165, padx=8, pady=8)
        self.file_label.pack(fill="x", padx=14, pady=6)
        self.send_button = ttk.Button(sidebar, text="Send recording",
                                      command=self.send_recording)
        self.send_button.pack()
        self.send_button.state(["disabled"])
        self.transfer_bar = ttk.Progressbar(sidebar, maximum=100)
        self.transfer_bar.pack(fill="x", padx=16, pady=(8, 2))
        tk.Label(sidebar, textvariable=self.transfer_var, bg=self.BG, fg=self.MUTED,
                 wraplength=175, font=("Arial", 9)).pack()
        tk.Label(sidebar, textvariable=self.received_var, bg=self.BG, fg=self.MUTED,
                 wraplength=175, font=("Arial", 9)).pack(pady=(4, 0))

        bottom = tk.Frame(self, bg=self.BG,
            highlightbackground=self.BORDER, highlightthickness=1)
        bottom.grid(row=1, column=0, sticky="ew")
        bottom.columnconfigure(1, weight=1)
        controls = tk.Frame(bottom, bg=self.BG)
        controls.grid(row=0, column=0, padx=18, pady=12)
        self.microphone = tk.StringVar()
        self.camera = tk.StringVar()
        tk.Label(controls, text="Microphone", bg=self.BG, fg=self.INK).grid(
            row=0, column=0, sticky="w", pady=5)
        self.mic_combo = ttk.Combobox(controls, textvariable=self.microphone,
            state="readonly", width=30)
        self.mic_combo.grid(row=0, column=1, padx=(10, 0), pady=5)
        tk.Label(controls, text="Camera", bg=self.BG, fg=self.INK).grid(
            row=1, column=0, sticky="w", pady=5)
        self.camera_combo = ttk.Combobox(controls, textvariable=self.camera,
            state="readonly", width=30)
        self.camera_combo.grid(row=1, column=1, padx=(10, 0), pady=5)
        self.enable_button = ttk.Button(controls, text="Enable camera + mic",
            command=self.enable_devices)
        self.enable_button.grid(row=2, column=0, columnspan=2, sticky="ew", pady=3)
        self.disable_button = ttk.Button(controls, text="Disable camera + mic",
            command=self.disable_devices)
        self.disable_button.grid(row=3, column=0, columnspan=2, sticky="ew", pady=3)
        self.refresh_button = ttk.Button(controls, text="Refresh device list",
            command=self.refresh_devices)
        self.refresh_button.grid(row=4, column=0, columnspan=2, sticky="ew", pady=3)
        self.mic_meter = ttk.Progressbar(controls, maximum=100)
        self.mic_meter.grid(row=5, column=0, columnspan=2, sticky="ew", pady=7)

        record_area = tk.Frame(bottom, bg=self.BG)
        record_area.grid(row=0, column=1, padx=12)
        self.record_canvas = tk.Canvas(record_area, width=110, height=110,
            bg=self.BG, highlightthickness=0, cursor="hand2", takefocus=True)
        self.record_canvas.pack()
        for event in ("<Button-1>", "<Return>", "<space>"):
            self.record_canvas.bind(event, lambda e: self.primary_action())
        self.record_label = tk.Label(record_area, text="Record", bg=self.BG,
            fg=self.INK)
        self.record_label.pack()
        self.draw_record()

        folder_area = tk.Frame(bottom, bg=self.BG)
        folder_area.grid(row=0, column=2, padx=24)
        folder = tk.Canvas(folder_area, width=90, height=70, bg=self.BG,
            highlightthickness=0, cursor="hand2", takefocus=True)
        folder.pack()
        folder.create_polygon(10, 15, 33, 15, 43, 24, 76, 24, 76, 58, 10, 58,
            fill="#ffe4a0", outline="#bc8a28", width=2)
        folder.create_polygon(10, 31, 81, 31, 72, 58, 10, 58,
            fill="#ffd16a", outline="#bc8a28", width=2)
        for event in ("<Button-1>", "<Return>", "<space>"):
            folder.bind(event, lambda e: self.choose_recording())
        tk.Label(folder_area, text="Browse recordings", bg=self.BG,
            fg=self.INK).pack()

        self.status = tk.StringVar(value="Select devices, then enable camera + mic.")
        tk.Label(self, textvariable=self.status, bg="#eaf0f6", fg=self.INK,
            anchor="w", padx=12, pady=8, wraplength=900).grid(
            row=2, column=0, sticky="ew")

    def draw_stage(self, event=None):
        if self.video_visible:
            return
        self.stage.delete("placeholder")
        x, y = self.stage.winfo_width() / 2, self.stage.winfo_height() / 2
        self.stage.create_oval(x-44, y-60, x+44, y+28, outline="#b6c0cf",
            width=4, tags="placeholder")
        self.stage.create_line(x-56, y-72, x+56, y+40, fill="#b6c0cf",
            width=5, tags="placeholder")
        self.stage.create_text(x, y+72, text="No user connected", fill=self.INK,
            font=("Arial", 20), tags="placeholder")
        self.stage.create_text(x, y+103, text="Their recording's video plays here",
            fill=self.MUTED, tags="placeholder")

    def preview_resized(self, event=None):
        if self.camera_capture is None:
            self.draw_preview()

    def draw_preview(self, event=None):
        self.preview.delete("all")
        self.preview.create_text(self.preview.winfo_width()/2,
            self.preview.winfo_height()/2,
            text="Your camera is off", fill=self.MUTED)

    def primary_action(self):
        if self.connected:
            self.toggle_playback()
        else:
            self.toggle_record()

    def draw_record(self):
        c = self.record_canvas
        c.delete("all")
        if self.connected:
            c.create_oval(10, 10, 100, 100, fill="#2e9e5b", outline="#1f7a43", width=3)
            if self.is_playing or self.play_pending:
                c.create_rectangle(39, 39, 71, 71, fill="white", outline="")
            else:
                c.create_polygon(44, 33, 44, 77, 78, 55, fill="white", outline="")
        else:
            c.create_oval(10, 10, 100, 100, fill="#e73545", outline="#ad2330", width=3)
            if self.is_recording:
                c.create_rectangle(39, 39, 71, 71, fill="white", outline="")

    def refresh_primary(self):
        self.draw_record()
        if not self.is_recording and not self.is_playing and not self.play_pending:
            self.record_label.configure(text="Play" if self.connected else "Record")
        ready = (self.connected and self.selected_recording is not None
                 and not self.transfer_busy)
        self.send_button.state(["!disabled"] if ready else ["disabled"])

    def connect_clicked(self):
        code = self.code_entry.get().strip()
        if code:
            self.request_connect(code)

    def choose_recording(self):
        initial = self.recordings_dir if self.recordings_dir.is_dir() else Path.home()
        selected = filedialog.askopenfilename(
            parent=self, title="Select a recording", initialdir=str(initial),
            filetypes=[("Recordings", "*.wav *.avi *.mp4 *.mov *.mkv *.mp3 *.m4a *.flac *.ogg *.webm"),
                       ("All files", "*")])
        if selected:
            self.selected_recording = Path(selected)
            self.file_label.configure(text=self.selected_recording.name)
            self.status.set(f"Selected: {self.selected_recording.name}.")
            self.refresh_primary()
            self.prepare_expression_reference()