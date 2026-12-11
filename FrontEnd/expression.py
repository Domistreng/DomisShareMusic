"""Expression tracking: align live audio against a reference recording.

Extracts, per live frame: ref position, tempo ratio (live vs reference),
and gain difference in dB. numpy + stdlib only (matplotlib optional, for
the plot when run as a script).

CLI:  python expression.py reference.wav live.wav [plot.png]
"""
import wave
import numpy as np

FS = 22050          # internal feature sample rate
HOP = 512           # frames hop (23.2 ms)
NFFT = 4096
WIN = np.hanning(NFFT)
FMIN, FMAX = 55.0, 4200.0


def load_wav(path):
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise RuntimeError("Only 16-bit PCM WAV is supported.")
        ch, sr = w.getnchannels(), w.getframerate()
        raw = w.readframes(w.getnframes())
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch)[:, 0]
    return np.ascontiguousarray(data), sr


def resample(x, sr, dst=FS):
    if sr == dst:
        return x
    n = int(len(x) * dst / sr)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


_bin_to_pc = None
def _pc_matrix():
    global _bin_to_pc
    if _bin_to_pc is None:
        freqs = np.fft.rfftfreq(NFFT, 1.0 / FS)
        P = np.zeros((len(freqs), 12), dtype=np.float32)
        ok = (freqs >= FMIN) & (freqs <= FMAX)
        midi = 69 + 12 * np.log2(np.maximum(freqs[ok], 1e-9) / 440.0)
        pc = np.rint(midi).astype(int) % 12
        P[np.nonzero(ok)[0], pc] = 1.0
        _bin_to_pc = P
    return _bin_to_pc


def extract_features(x):
    """Return (chroma (n,12) unit-norm, rms (n,), hop_seconds)."""
    n = 1 + max(0, (len(x) - NFFT) // HOP)
    idx = np.arange(NFFT)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * WIN[None, :]
    S = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    C = np.log1p(100.0 * (S @ _pc_matrix()))
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-9)
    nrs = max(1, len(x) // HOP)
    rdx = np.arange(HOP)[None, :] + HOP * np.arange(nrs)[:, None]
    rms = np.sqrt(np.mean(x[rdx] ** 2, axis=1)) + 1e-9
    if len(rms) > len(C):
        rms = rms[:len(C)]
    elif len(rms) < len(C):
        rms = np.concatenate([rms, np.full(len(C) - len(rms), rms[-1])])
    return C.astype(np.float32), rms.astype(np.float32), HOP / FS


class OnlineAligner:
    """Incremental banded DTW. push() one live chroma frame at a time.

    During the first `lock_frames` live frames the estimated position is
    slaved 1:1 to the live clock (tempo ratio exactly 1.0), because the
    count-in region has no live musical signal to align against. After the
    lock, normal DTW tracking resumes from the correct position.
    """

    def __init__(self, ref_chroma, ref_rms, band=120, pen=0.02,
                 step_min=0.6, step_max=1.4, ratio_win=90, lock_frames=0):
        self.refC = ref_chroma
        self.refR = ref_rms
        self.band = band
        self.pen = pen
        self.step_min, self.step_max = step_min, step_max
        self.ratio_win = ratio_win
        self.lock_frames = lock_frames
        self.buf = []
        self.buf_rms = []
        self.t0 = 0
        self.t = 0
        self.s = 0
        self.D = None
        self.need_recompute = True
        self.hist_j = []
        self.tempo = 1.0
        self.gain_db = 0.0

    def _rows(self):
        return min(self.s + self.band, len(self.refC)) - self.s

    def _recompute(self):
        W = self._rows()
        L = len(self.buf)
        B = np.stack(self.buf) if L else np.zeros((0, 12), np.float32)
        C = 1.0 - self.refC[self.s:self.s + W] @ B.T if L else np.ones((W, 0), np.float32)
        D = np.full((W, L), 1e6, dtype=np.float32)
        if L and W:
            D[0, 0] = C[0, 0]
            for j in range(1, W):
                D[j, 0] = C[j, 0] + D[j - 1, 0] + self.pen
            for i in range(1, L):
                p, prev = C[:, i], D[:, i - 1]
                D[0, i] = p[0] + prev[0] + self.pen
                acc = D[0, i]
                for j in range(1, W):
                    acc = min(acc + self.pen, min(prev[j - 1], prev[j] + self.pen)) + p[j]
                    D[j, i] = acc
        self.D = D
        self.need_recompute = False

    def _push_column(self, x):
        W = self._rows()
        c = 1.0 - self.refC[self.s:self.s + W] @ x
        prev = self.D[:, -1]
        col = np.empty(W, dtype=np.float32)
        col[0] = c[0] + prev[0] + self.pen
        acc = col[0]
        for j in range(1, W):
            acc = min(acc + self.pen, min(prev[j - 1], prev[j] + self.pen)) + c[j]
            col[j] = acc
        self.D = np.hstack([self.D, col[:, None]])

    def push(self, chroma, rms):
        t = self.t
        self.buf.append(np.asarray(chroma, dtype=np.float32))
        self.buf_rms.append(float(rms))
        self.t += 1
        W = self._rows()
        if self.need_recompute or len(self.buf) < 2:
            self._recompute()
        else:
            self._push_column(chroma)
        if t < self.lock_frames:
            # count-in lock: no live signal yet, both timelines advance 1:1
            j_new = self.hist_j[-1] + 1.0 if self.hist_j else 0.0
            self.hist_j.append(j_new)
            self._maybe_slide(j_new)
            return {"t": t, "j": j_new, "tempo": 1.0, "gain_db": 0.0}
        raw = self.s + int(np.argmin(self.D[:, -1]))
        if self.hist_j:
            step = min(max(raw - self.hist_j[-1], self.step_min), self.step_max)
            j_new = self.hist_j[-1] + step
        else:
            j_new = float(raw)
        self.hist_j.append(j_new)
        if len(self.hist_j) >= self.ratio_win:
            y = np.asarray(self.hist_j[-self.ratio_win:])
            xw = np.arange(self.ratio_win, dtype=np.float32)
            slope = np.polyfit(xw, y, 1)[0]
            r = float(np.clip(slope, 0.5, 2.0))
            self.tempo = 0.8 * self.tempo + 0.2 * r
        jr = int(min(max(round(j_new), 0), len(self.refR) - 1))
        db = 20.0 * np.log10((rms + 1e-9) / (self.refR[jr] + 1e-9))
        db = float(np.clip(db, -20.0, 20.0))
        self.gain_db = 0.85 * self.gain_db + 0.15 * db
        self._maybe_slide(j_new)
        return {"t": t, "j": j_new, "tempo": self.tempo, "gain_db": self.gain_db}

    def _maybe_slide(self, j_new):
        col = j_new - self.s
        if col > 0.75 * self.band or (col < 0.15 * self.band and self.s > 0):
            keep = self.band // 2
            drop = max(0, len(self.buf) - keep)
            if drop:
                self.buf = self.buf[drop:]
                self.buf_rms = self.buf_rms[drop:]
                self.t0 += drop
                self.s = int(max(0, min(round(j_new) - 0.4 * self.band,
                                        len(self.refC) - self.band)))
                self.need_recompute = True


def analyze_offline(ref, sr_ref, live, sr_live):
    """Align live against ref. Returns dict of per-live-frame arrays."""
    refC, refR, hs = extract_features(resample(ref, sr_ref))
    liveC, liveR, _ = extract_features(resample(live, sr_live))
    al = OnlineAligner(refC, refR)
    out = [al.push(c, r) for c, r in zip(liveC, liveR)]
    return {"hop": hs,
            "t": np.array([o["t"] for o in out]) * hs,
            "j": np.array([o["j"] for o in out]) * hs,
            "tempo": np.array([o["tempo"] for o in out]),
            "gain_db": np.array([o["gain_db"] for o in out]),
            "ref_len": len(refC) * hs}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("usage: python expression.py reference.wav live.wav [plot.png]")
        sys.exit(1)
    ref, sr1 = load_wav(sys.argv[1])
    live, sr2 = load_wav(sys.argv[2])
    res = analyze_offline(ref, sr1, live, sr2)
    t, ref_t = res["t"], res["j"]
    print(f"live duration {t[-1]:.1f} s, matched reference 0 -> {ref_t[-1]:.1f} s "
          f"(of {res['ref_len']:.1f} s)")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(3, 1, figsize=(10, 8), sharex=True)
        ax[0].plot(t, ref_t)
        ax[0].set_ylabel("matched ref position (s)")
        ax[0].set_title("Online alignment: " + sys.argv[1] + " vs " + sys.argv[2])
        ax[1].plot(t, res["tempo"], color="tab:red")
        ax[1].axhline(1.0, color="k", lw=0.5)
        ax[1].set_ylabel("tempo ratio (live/ref)")
        ax[2].plot(t, res["gain_db"], color="tab:blue")
        ax[2].axhline(0.0, color="k", lw=0.5)
        ax[2].set_ylabel("gain (dB)")
        ax[2].set_xlabel("live time (s)")
        fig.tight_layout()
        out = sys.argv[3] if len(sys.argv) > 3 else "expression_plot.png"
        fig.savefig(out, dpi=110)
        print("wrote", out)
    except ImportError:
        for i in range(0, len(t), 20):
            print(f"t={t[i]:6.2f}  ref={ref_t[i]:6.2f}  tempo={res['tempo'][i]:.3f}"
                  f"  gain={res['gain_db'][i]:+.1f} dB")