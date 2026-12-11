"""Live expression following: stream mic audio into the OnlineAligner.

LiveFollower runs in its own thread, fed int16 mono mic blocks from the
sounddevice callback. It emits {"tempo", "gain_db"} dicts at ~5 Hz:
  send(msg)  -- handed to the network control channel
  emit(msg)  -- handed to the UI event queue
FollowMixin glues this into RecordingApp.

Count-in lock: for the first LOCK_MARGIN_S seconds after the piece's
count-in, the live stream is silent (the musicians are listening to the
click), so alignment is slaved 1:1 and exactly tempo=1.0 / gain=0 dB is
reported.
"""
import threading
import queue
import numpy as np

from piece import BPM, COUNT_IN_BEATS
from expression import (FS, HOP, NFFT, WIN, _pc_matrix, OnlineAligner,
                        extract_features, resample, load_wav)

LOCK_MARGIN_S = 1.0


class LiveFollower(threading.Thread):
    def __init__(self, ref_chroma, ref_rms, mic_sr, send, emit, every=8,
                 lock_seconds=None):
        super().__init__(daemon=True)
        if lock_seconds is None:
            lock_seconds = COUNT_IN_BEATS * 60.0 / BPM + LOCK_MARGIN_S
        self.lock_frames = int(lock_seconds * FS / HOP)
        self.al = OnlineAligner(ref_chroma, ref_rms, lock_frames=self.lock_frames)
        self.ratio = float(mic_sr) / FS      # mic samples per FS sample
        self.send = send                     # callable(dict) -> network
        self.emit = emit                     # callable(dict) -> UI event queue
        self.every = every
        self.q = queue.Queue(maxsize=256)
        self.fs_buf = np.zeros(0, np.float32)   # audio at internal FS
        self.mic_buf = np.zeros(0, np.float32)  # audio at mic sample rate
        self.mic_base = 0                     # global index of mic_buf[0]
        self.fs_written = 0                   # FS samples produced so far
        self.frames = 0
        self.dropped = 0

    def feed(self, block):          # called from the audio callback thread
        try:
            self.q.put_nowait(block)
        except queue.Full:
            self.dropped += 1

    def stop(self):
        try:
            self.q.put_nowait(None)
        except queue.Full:
            pass

    def _pump(self):
        # Produce FS-domain samples from mic_buf. A 64-sample tail of mic
        # history is kept so interpolation stays continuous across blocks.
        avail = len(self.mic_buf)
        if avail < 64:
            return
        last_mic = self.mic_base + avail - 8      # safe global mic position
        n_next = int(last_mic / self.ratio)        # FS samples producible
        if n_next <= self.fs_written:
            return
        qs = np.arange(self.fs_written, n_next) * self.ratio - self.mic_base
        seg = np.interp(qs, np.arange(avail), self.mic_buf).astype(np.float32)
        self.fs_buf = np.concatenate([self.fs_buf, seg])
        self.fs_written = n_next
        trim = avail - 64
        if trim > 0:
            self.mic_buf = self.mic_buf[trim:]
            self.mic_base += trim

    def run(self):
        P = _pc_matrix()
        while True:
            blk = self.q.get()
            if blk is None:
                return
            x = np.asarray(blk, dtype=np.float32) / 32768.0
            self.mic_buf = np.concatenate([self.mic_buf, x])
            self._pump()
            while len(self.fs_buf) >= NFFT:
                fr = self.fs_buf[:NFFT] * WIN
                S = np.abs(np.fft.rfft(fr)) ** 2
                c = np.log1p(100.0 * (S @ P))
                c /= max(np.linalg.norm(c), 1e-9)
                r = float(np.sqrt(np.mean(self.fs_buf[:HOP] ** 2)) + 1e-9)
                out = self.al.push(c.astype(np.float32), r)
                self.fs_buf = self.fs_buf[HOP:]
                self.frames += 1
                if self.frames % self.every == 0:
                    if self.frames <= self.lock_frames:
                        msg = {"tempo": 1.0, "gain_db": 0.0}
                    else:
                        msg = {"tempo": float(out["tempo"]),
                               "gain_db": float(out["gain_db"])}
                    self.send(msg)
                    self.emit(msg)


class FollowMixin:
    # expected app attrs: follower, expr_ready, expr_ref (init: None/False/None)
    def prepare_expression_reference(self):
        wav = getattr(self, "selected_recording", None)
        if wav is None:
            return
        wav = wav if wav.suffix.lower() == ".wav" else wav.with_suffix(".wav")
        if not wav.is_file():
            return
        self.expr_ready = False
        threading.Thread(target=self._expr_prep, args=(wav,), daemon=True).start()

    def _expr_prep(self, wav):
        try:
            data, sr = load_wav(wav)
            C, R, _ = extract_features(resample(data, sr))
            self.expr_ref = (C, R)
            self.expr_ready = True
            self.net_events.put(("features_ready", None))
        except Exception as exc:
            self.expr_ready = False
            self.status.set(f"Expression features failed: {exc}")

    def start_follower(self):
        if self.follower is not None or not self.connected or not self.expr_ready:
            return
        ref = getattr(self, "expr_ref", None)
        if ref is None:
            return

        def send(m):
            self.send_control({"type": "expr", **m})

        def emit(m):
            self.net_events.put(("local_expr", (m["tempo"], m["gain_db"])))

        self.follower = LiveFollower(ref[0], ref[1], self.sample_rate, send, emit)
        self.follower.start()
        self.status.set("Expression following active.")

    def stop_follower(self):
        f, self.follower = self.follower, None
        if f is not None:
            f.stop()