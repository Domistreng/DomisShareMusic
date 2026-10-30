import queue
import threading
import time
import wave
from datetime import datetime
from tkinter import messagebox
import cv2

class RecordingMixin:
    def toggle_record(self):
        if self.is_recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self):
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
                cv2.VideoWriter_fourcc(*"MJPG"), 30.0, (width, height))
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
            self.started = time.monotonic()
            self.is_recording = True
            self.draw_record()
            self.status.set("Recording locally: WAV audio and separate silent AVI video.")
        except Exception as exc:
            if wav_file is not None:
                wav_file.close()
            if self.video_writer is not None:
                self.video_writer.release()
                self.video_writer = None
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
        # Stop callbacks before finalizing the queue, so no samples follow the sentinel.
        try:
            if self.audio_stream is not None:
                self.audio_stream.stop()
        except Exception as exc:
            stop_error = str(exc)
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
        self.draw_record()
        self.record_label.configure(text="Record")
        self.selected_recording = self.recording_base.with_suffix(".wav")
        self.file_label.configure(text=f"{self.selected_recording.name}\n\nVideo:\n{self.recording_base.name}.avi")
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