import queue
import time
from tkinter import messagebox
import numpy as np

class AudioMixin:
    
    def audio_callback(self, indata, frames, timing, status):
        if status:
            self.audio_overflow = True
        samples = indata.astype(np.float32) / 32768.0
        self.mic_level = float(np.sqrt(np.mean(samples * samples)))
        if self.is_recording and self.audio_queue is not None:
            try:
                self.audio_queue.put_nowait(indata.copy())
            except queue.Full:
                self.audio_overflow = True

    def update_mic_meter(self):
        self.mic_meter["value"] = min(100, self.mic_level * 400)
        if self.is_recording:
            seconds = int(time.monotonic() - self.started)
            self.record_label.configure(text=f"Stop — {seconds//60:02d}:{seconds%60:02d}")
            if self.audio_error:
                error = self.audio_error
                self.stop_recording()
                messagebox.showerror("Audio recording failed", error, parent=self)
        if not self.closing:
            self.meter_job = self.after(100, self.update_mic_meter)