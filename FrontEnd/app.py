import tkinter as tk
from pathlib import Path
from ui import UIMixin
from devices import DevicesMixin
from camera import CameraMixin
from audio import AudioMixin
from recording import RecordingMixin
from network import NetworkMixin

class RecordingApp(
    UIMixin,
    DevicesMixin,
    CameraMixin,
    AudioMixin,
    RecordingMixin,
    NetworkMixin,
    tk.Tk
):
    BG = "#f7f8fa"
    INK = "#263244"
    MUTED = "#748094"
    BORDER = "#d8dee8"
    
    def __init__(self):
        super().__init__()
        
        self.closing = False
        
        self.title("DomisMusicV2")
        self.geometry("1160x760")
        self.minsize(850, 580)
        self.configure(bg=self.BG)
        
        self.selected_recording = None
        self.recordings_dir = (
            Path.home() / "Recordings"
        )
        
        self.camera_capture = None
        self.camera_job = None
        self.latest_frame = None
        self.preview_image = None
        
        self.audio_stream = None
        self.mic_level = 0.0
        self.sample_rate = 48000
        
        self.microphone_devices = {}
        self.camera_devices = {}
        
        self.is_recording = False
        self.recording_demo = False
        self.audio_queue = None
        self.audio_thread = None
        self.audio_error = None
        self.audio_overflow = False
        self.video_writer = None
        self.recording_base = None
        
        self.meter_job = None
        self.build_ui()
        
        self.start_network()
        
        self.protocol("WM_DELETE_WINDOW", self.close)
        
        self.after(100, self.refresh_devices)
        
        self.update_mic_meter()
        
    def close(self):
        self.closing = True
        
        self.disable_devices()
        
        if self.meter_job:
            self.after_cancel(self.meter_job)
            self.meter_job = None
            
        self.destroy()