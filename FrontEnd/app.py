import tkinter as tk
from pathlib import Path

from ui import UIMixin
from devices import DevicesMixin
from camera import CameraMixin
from audio import AudioMixin
from recording import RecordingMixin
from playback import PlaybackMixin
from transfer import TransferMixin
from network import NetworkMixin
from follow import FollowMixin


class RecordingApp(
    UIMixin,
    DevicesMixin,
    CameraMixin,
    AudioMixin,
    RecordingMixin,
    PlaybackMixin,
    TransferMixin,
    NetworkMixin,
    FollowMixin,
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
        self.recordings_dir = Path.home() / "Recordings"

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
        self.started = 0.0

        # count-in and constant-rate video
        self.countin_click = None
        self.countin_pos = 0
        self.record_t0 = 0.0
        self.video_frames_written = 0

        # connection state (updated from network events)
        self.connected = False
        self.rtt_ms = None

        # playback of the other user's recording
        self.is_playing = False
        self.play_pending = False
        self.play_audio = None
        self.play_sr = 0
        self.play_pos = 0
        self.play_done = False
        self.play_stream = None
        self.play_cap = None
        self.play_fps = 30
        self.play_vid_idx = -1
        self.play_job = None
        self.video_visible = False
        self.stage_image = None
        self.received_audio = None
        self.received_video = None

        # file transfer
        self.transfer_busy = False
        self.rx_file = None
        self.rx_path = None
        self.rx_role = "audio"
        self.rx_size = 0
        self.rx_got = 0
        self.rx_reported = 0
        
        # expression following
        self.follower = None
        self.expr_ready = False
        self.expr_ref = None
        
        self.ghost = None

        self.meter_job = None
        self.build_ui()
        self.start_network()

        self.protocol("WM_DELETE_WINDOW", self.close)

        self.after(100, self.refresh_devices)

        self.update_mic_meter()

    def close(self):
        self.closing = True

        self.stop_playback()
        self.stop_click()
        self.disable_devices()

        if self.meter_job:
            self.after_cancel(self.meter_job)
            self.meter_job = None

        self.destroy()