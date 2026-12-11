import wave
from tkinter import messagebox

import cv2
import numpy as np
import sounddevice as sd
from PIL import Image, ImageTk

from piece import BPM, COUNT_IN_BEATS, VIDEO_FPS, PLAY_LEAD_S
from stretch import GhostPlayer


def make_countin(sample_rate):
    beat = int(round(sample_rate * 60.0 / BPM))
    out = np.zeros(beat * COUNT_IN_BEATS, dtype=np.float32)
    n = int(sample_rate * 0.05)
    t = np.arange(n) / sample_rate
    envelope = np.exp(-t * 70)
    for i in range(COUNT_IN_BEATS):
        freq = 1500.0 if i == 0 else 1000.0
        level = 0.8 if i == 0 else 0.6
        out[i * beat:i * beat + n] += np.sin(2 * np.pi * freq * t) * envelope * level
    return (out * 32767).astype(np.int16)


class PlaybackMixin:
    # ---------- count-in click to the headphones ----------
    def play_countin_click(self):
        try:
            out_sr = int(sd.query_devices(kind="output")["default_samplerate"])
            click = make_countin(out_sr).astype(np.float32) / 32768.0
            sd.play(click, samplerate=out_sr)
        except Exception as exc:
            self.status.set(f"Count-in click could not play to the headphones: {exc}")

    def stop_click(self):
        try:
            sd.stop()
        except Exception:
            pass

    # ---------- play / stop requests ----------
    def play_position_s(self):
        if not self.play_sr:
            return 0.0
        return self.play_pos / self.play_sr

    def toggle_playback(self):
        if self.is_playing or self.play_pending:
            self.stop_playback(notify=True, message="Playback stopped.")
        else:
            self.request_play()

    def request_play(self):
        if self.received_audio is None:
            self.status.set("You have not received the other user's recording yet.")
            return
        self.send_control({"type": "play", "lead": PLAY_LEAD_S})
        self.play_pending = True
        self.refresh_primary()
        self.after(int(PLAY_LEAD_S * 1000), self.start_playback)

    def on_remote_play(self, lead):
        if self.is_playing or self.play_pending:
            return
        if self.received_audio is None:
            self.status.set("The other user pressed Play, but you have not received their recording.")
            return
        one_way = (self.rtt_ms or 0.0) / 2000.0
        delay = max(0.0, float(lead) - one_way)
        self.play_pending = True
        self.refresh_primary()
        self.after(int(delay * 1000), self.start_playback)

    # ---------- audio engine ----------
    @staticmethod
    def _load_wav(path):
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2:
                raise RuntimeError("Only 16-bit WAV files are supported.")
            channels = w.getnchannels()
            sr = w.getframerate()
            raw = w.readframes(w.getnframes())
        data = np.frombuffer(raw, dtype="<i2")
        if channels > 1:
            data = data.reshape(-1, channels)[:, 0]
        return np.ascontiguousarray(data, dtype=np.int16), sr

    @staticmethod
    def _resample(data, src_rate, dst_rate):
        n = int(len(data) * dst_rate / src_rate)
        x = np.linspace(0, len(data) - 1, n)
        return np.interp(x, np.arange(len(data)), data).astype(np.int16)

    def _open_output(self, sample_rate):
        return sd.OutputStream(samplerate=sample_rate, channels=1, dtype="int16",
                               callback=self.playback_callback,
                               finished_callback=self.playback_finished)

    def playback_callback(self, outdata, frames, timing, status):
        ghost = self.ghost
        if ghost is not None:
            blk = ghost.read(frames)
            outdata[:, 0] = (np.clip(blk, -1.0, 1.0) * 32767).astype(np.int16)
            self.play_pos = int(ghost.pos)
            if ghost.finished():
                raise sd.CallbackStop
            return
        # legacy flat-rate path (used only if the ghost engine did not start)
        audio = self.play_audio
        start = self.play_pos
        chunk = audio[start:start + frames]
        n = len(chunk)
        outdata[:n, 0] = chunk
        if n < frames:
            outdata[n:, 0] = 0
            self.play_pos = start + n
            raise sd.CallbackStop
        self.play_pos = start + frames

    def playback_finished(self):
        self.play_done = True

    def apply_remote_expression(self, tempo, db):
        ghost = self.ghost
        if ghost is not None:
            ghost.set_remote(tempo, db)

    def start_playback(self):
        if not self.play_pending or self.is_playing:
            return
        self.play_pending = False
        if self.received_audio is None:
            self.refresh_primary()
            return
        try:
            data, sr = self._load_wav(self.received_audio)
            self.play_audio = data
            self.play_sr = sr
            self.play_pos = 0
            self.play_done = False
            try:
                self.play_stream = self._open_output(sr)
            except Exception:
                out_sr = int(sd.query_devices(kind="output")["default_samplerate"])
                if out_sr == sr:
                    raise
                self.play_audio = self._resample(data, sr, out_sr)
                self.play_sr = out_sr
                self.play_stream = self._open_output(out_sr)
            self.ghost = (GhostPlayer(self.play_audio, self.play_sr)
                          if len(self.play_audio) > 8192 else None)
            cap = None
            if self.received_video is not None:
                cap = cv2.VideoCapture(str(self.received_video))
                if not cap.isOpened():
                    cap.release()
                    cap = None
            self.play_cap = cap
            self.play_fps = cap.get(cv2.CAP_PROP_FPS) if cap is not None else 0 or VIDEO_FPS
            self.play_vid_idx = -1
            self.is_playing = True
            self.play_stream.start()
            self.refresh_primary()
            self.status.set("Playing the other user's recording.")
            if not self.expr_ready:
                self.prepare_expression_reference()
            self.start_follower()
            self.play_job = self.after(15, self.playback_tick)
        except Exception as exc:
            self.stop_playback()
            messagebox.showerror("Playback failed", str(exc), parent=self)

    def playback_tick(self):
        self.play_job = None
        if not self.is_playing:
            return
        if self.play_done:
            self.stop_playback(message="Playback finished.")
            return
        self.show_video_frame()
        self.play_job = self.after(15, self.playback_tick)

    def show_video_frame(self):
        cap = self.play_cap
        if cap is None:
            return
        target = int(self.play_pos / self.play_sr * self.play_fps)
        if target <= self.play_vid_idx:
            return
        ok = True
        while self.play_vid_idx < target and ok:
            ok = cap.grab()
            self.play_vid_idx += 1
        if not ok:
            return
        ok, frame = cap.retrieve()
        if not ok:
            return
        w = max(1, self.stage.winfo_width())
        h = max(1, self.stage.winfo_height())
        image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        scale = min(w / image.width, h / image.height)
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
        self.stage_image = ImageTk.PhotoImage(image)
        self.stage.delete("placeholder")
        self.stage.delete("video")
        self.stage.create_image(w // 2, h // 2, image=self.stage_image, anchor="center", tags="video")
        self.video_visible = True

    def stop_playback(self, notify=False, message=None):
        was_active = self.is_playing or self.play_pending
        self.play_pending = False
        self.is_playing = False
        self.stop_follower()
        if self.play_job is not None:
            self.after_cancel(self.play_job)
            self.play_job = None
        stream = self.play_stream
        self.play_stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self.ghost = None
        self.play_audio = None
        cap = self.play_cap
        self.play_cap = None
        if cap is not None:
            cap.release()
        self.video_visible = False
        self.stage.delete("video")
        self.stage_image = None
        self.draw_stage()
        self.refresh_primary()
        if message:
            self.status.set(message)
        if notify and was_active:
            self.send_control({"type": "stop"})