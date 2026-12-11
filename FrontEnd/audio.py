import queue
import time
from tkinter import messagebox

import numpy as np

from piece import BPM, COUNT_IN_BEATS


class AudioMixin:

    def audio_callback(self, indata, frames, timing, status):
        if status:
            self.audio_overflow = True
        samples = indata.astype(np.float32) / 32768.0
        self.mic_level = float(np.sqrt(np.mean(samples * samples)))
        if self.is_recording and self.audio_queue is not None:
            block = indata.copy()
            click = self.countin_click
            if click is not None and self.countin_pos < len(click):
                n = min(len(block), len(click) - self.countin_pos)
                block[:n, 0] = click[self.countin_pos:self.countin_pos + n]
                self.countin_pos += n
            try:
                self.audio_queue.put_nowait(block)
            except queue.Full:
                self.audio_overflow = True
        f = self.follower
        if f is not None and self.is_playing and not self.is_recording:
            f.feed(indata[:, 0].copy())

    def update_mic_meter(self):
        self.mic_meter["value"] = min(100, self.mic_level * 400)
        if self.is_recording:
            elapsed = time.monotonic() - self.started
            beat_s = 60.0 / BPM
            if elapsed < COUNT_IN_BEATS * beat_s:
                self.record_label.configure(text=f"Count-in {int(elapsed // beat_s) + 1}")
            else:
                seconds = int(elapsed)
                self.record_label.configure(text=f"Stop — {seconds//60:02d}:{seconds%60:02d}")
            if self.audio_error:
                error = self.audio_error
                self.stop_recording()
                messagebox.showerror("Audio recording failed", error, parent=self)
        elif self.is_playing:
            seconds = int(self.play_position_s())
            self.record_label.configure(text=f"Stop — {seconds//60:02d}:{seconds%60:02d}")
        elif self.play_pending:
            self.record_label.configure(text="Starting...")
        if not self.closing:
            self.meter_job = self.after(100, self.update_mic_meter)