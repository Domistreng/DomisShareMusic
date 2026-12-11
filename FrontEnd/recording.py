import queue
import threading
import time
import wave
from datetime import datetime
from tkinter import messagebox

import cv2

from piece import VIDEO_FPS
from playback import make_countin


class RecordingMixin:
    def toggle_record(self):
        if self.is_recording:
            self.stop_recording()
        else:
            self.start_recording()

    def write_video_frame(self, frame):
        if not self.is_recording or self.video_writer is None:
            return
        target = int((time.monotonic() - self.record_t0) * VIDEO_FPS) + 1
        while self.video_frames_written < target:
            self.video_writer.write(frame)
            self.video_frames_written += 1

    def start_recording(self):
        if self.connected:
            messagebox.showinfo("Solo mode only",
                "Recording is only available when you are not connected to another user.",
                parent=self)
            return
        if self.is_playing or self.play_pending:
            return
        if self.audio_stream is None or not self.audio_stream.active or self.latest_frame is None:
            messagebox.showwarning("Devices not ready",
                "Enable your camera and microphone and wait for the preview.", parent=self)
            return
        wav_file = None
        try:
            self.recordings_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
            self.recording_base = self.recordings_dir / f"session_{stamp}"
            height, width = self.latest_frame.shape[:2]
            self.video_writer = cv2.VideoWriter(
                str(self.recording_base.with_suffix(".avi")),
                cv2.VideoWriter_fourcc(*"MJPG"), float(VIDEO_FPS), (width, height))
            if not self.video_writer.isOpened():
                raise RuntimeError("Could not create video file with the MJPG codec.")
            wav_file = wave.open(str(self.recording_base.with_suffix(".wav")), "wb")
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(self.sample_rate)
            self.audio_queue = queue.Queue(maxsize=256)
            self.audio_error = None
            self.audio_overflow = False
            self.audio_thread = threading.Thread(target=self.write_audio,
                args=(self.audio_queue, wav_file), daemon=True)
            self.audio_thread.start()
            self.countin_click = make_countin(self.sample_rate)
            self.countin_pos = 0
            self.video_frames_written = 0
            self.record_t0 = time.monotonic()
            self.started = self.record_t0
            self.is_recording = True
            self.refresh_primary()
            self.play_countin_click()
            self.status.set("Recording: four-beat count-in, then play. Saving WAV audio and AVI video.")
        except Exception as exc:
            if wav_file is not None:
                wav_file.close()
            if self.video_writer is not None:
                self.video_writer.release()
                self.video_writer = None
            self.countin_click = None
            messagebox.showerror("Recording failed to start", str(exc), parent=self)

    def write_audio(self, audio_queue, wav_file):
        try:
            with wav_file:
                while True:
                    block = audio_queue.get()
                    if block is None:
                        break
                    wav_file.writeframesraw(block.astype("<i2", copy=False).tobytes())
        except Exception as exc:
            self.audio_error = str(exc)

    def stop_recording(self, restart_audio=True):
        if not self.is_recording:
            return
        stop_error = None
        try:
            if self.audio_stream is not None:
                self.audio_stream.stop()
        except Exception as exc:
            stop_error = str(exc)
        if self.latest_frame is not None:
            self.write_video_frame(self.latest_frame)
        self.stop_click()
        self.countin_click = None
        self.is_recording = False
        if self.audio_thread is not None:
            while self.audio_thread.is_alive():
                try:
                    self.audio_queue.put(None, timeout=0.1)
                    break
                except queue.Full:
                    continue
            self.audio_thread.join()
            self.audio_thread = None
        if self.video_writer is not None:
            self.video_writer.release()
            self.video_writer = None
        self.audio_queue = None
        self.selected_recording = self.recording_base.with_suffix(".wav")
        self.file_label.configure(text=f"{self.selected_recording.name}\n\nVideo:\n{self.recording_base.name}.avi")
        self.refresh_primary()
        self.prepare_expression_reference()
        if self.audio_error or stop_error:
            self.status.set(f"Stopped with an error; files may be incomplete: {self.audio_error or stop_error}")
        elif self.audio_overflow:
            self.status.set("Files saved, but audio overflow occurred. Audio may have gaps.")
        else:
            self.status.set(f"Saved WAV and AVI: {self.recording_base.name}")
        if restart_audio and not self.closing and self.audio_stream is not None:
            try:
                self.audio_stream.start()
            except Exception as exc:
                self.audio_stream.close()
                self.audio_stream = None
                self.status.set(f"Recording saved; microphone restart failed: {exc}")