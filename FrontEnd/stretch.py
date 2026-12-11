"""Pitch-preserving variable-speed playback (WSOLA) with gain automation.

GhostPlayer wraps a mono int16 take. The audio callback calls read(frames);
the UI thread feeds expression via set_remote(tempo_ratio, gain_db) coming
from the partner's OnlineAligner. Source position advances at the smoothed
tempo ratio, so the take follows the partner's live phrasing while grains
are overlap-added at correlation-aligned offsets (pitch preserved).

Damping for mutual following: dead-zones, clamps, slew limits. Gain also
learns a constant session offset (mic level mismatch) right after the
count-in; tempo is NOT baselined -- a sustained tempo change is an
intentional musical choice and the ghost must follow it, not erase it.
"""
import numpy as np


class GhostPlayer:
    def __init__(self, data_i16, sr, win=2048, search=96):
        self.x = np.asarray(data_i16, dtype=np.float32) / 32768.0
        self.sr = sr
        self.W = win
        self.H = win // 2                     # synthesis hop (50% overlap)
        self.S = search
        ang = 0.5 * np.pi * np.linspace(0.0, 1.0, self.H, endpoint=False)
        self.ramp_up = np.sin(ang)            # equal-power crossfade
        self.ramp_dn = np.cos(ang)
        self.pos = 0.0                        # analysis position (samples)
        self.prev = None                      # previous grain (W,)
        self.tail = np.zeros(self.H, np.float32)
        self.pending = np.zeros(0, np.float32)
        self.done = False
        # expression state (targets written from UI thread, current in callback)
        self.r = 1.0
        self.r_t = 1.0
        self.g = 1.0
        self.g_t = 1.0
        self.g_prev = 1.0
        # gain baseline calibration (constant offset removal)
        self.ema_db = 0.0
        self.n_remote = 0

    # ---------- UI thread ----------
    def set_remote(self, tempo, gain_db):
        tempo = float(np.clip(tempo, 0.5, 2.0))
        gain_db = float(np.clip(gain_db, -30.0, 30.0))
        # --- tempo: dead-zone + clamp only ---
        if abs(tempo - 1.0) < 0.008:
            tempo = 1.0
        self.r_t = float(np.clip(tempo, 0.85, 1.18))
        # --- gain: baseline-correct a constant offset, then relative ---
        self.n_remote += 1
        if 30 <= self.n_remote <= 70:
            a = 0.10
        elif self.n_remote > 70:
            a = 0.005
        else:
            a = 0.0
        if a:
            self.ema_db += a * (gain_db - self.ema_db)
        corr_db = gain_db - self.ema_db
        if abs(corr_db) < 1.0:
            corr_db = 0.0
        self.g_t = float(10.0 ** (np.clip(corr_db, -12.0, 12.0) / 20.0))

    def finished(self):
        return self.done and len(self.pending) == 0

    # ---------- audio callback thread ----------
    def _grain(self):
        p0 = int(self.pos)
        if p0 + self.W > len(self.x):
            self.done = True
            return
        p0 = min(p0, len(self.x) - self.W)
        lo = max(0, p0 - self.S)
        hi = min(len(self.x) - self.H, p0 + self.S)
        idx = p0 - lo
        tnorm = float(np.linalg.norm(self.tail))
        if tnorm > 1e-4 and hi > lo:
            cand = np.lib.stride_tricks.sliding_window_view(self.x[lo:hi + self.H], self.H)
            cnorm = np.linalg.norm(cand, axis=1) + 1e-9
            scores = (cand @ self.tail) / (cnorm * tnorm)
            idx = int(np.argmax(scores))
        start = lo + idx
        grain = self.x[start:start + self.W]
        if self.prev is None:
            emit = grain[:self.H]
        else:
            emit = self.prev[self.H:] * self.ramp_dn + grain[:self.H] * self.ramp_up
        self.prev = grain
        self.tail = np.concatenate([self.tail, emit])[-self.H:]
        self.pending = np.concatenate([self.pending, emit])
        self.pos += self.H * self.r

    def _ensure(self, need):
        while len(self.pending) < need and not self.done:
            self._grain()

    def read(self, frames):
        self.r += float(np.clip(self.r_t - self.r, -0.004, 0.004))
        self.g *= float(2.0 ** np.clip(np.log2(max(self.g_t, 1e-9)) -
                                       np.log2(self.g), -0.03, 0.03))
        if not (self.done and len(self.pending) == 0):
            self._ensure(frames)
        n = min(frames, len(self.pending))
        out = np.empty(frames, np.float32)
        out[:n] = self.pending[:n]
        if n < frames:
            out[n:] = 0.0
        self.pending = self.pending[n:]
        g = self.g
        if abs(g - self.g_prev) > 1e-4:
            out *= np.linspace(self.g_prev, g, frames, endpoint=False)
        else:
            out *= g
        self.g_prev = g
        return out