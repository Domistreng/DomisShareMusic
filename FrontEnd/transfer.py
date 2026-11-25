import asyncio
import json
import threading
from pathlib import Path
from tkinter import messagebox

import cv2

from piece import FILE_CHUNK, SEND_WIDTH, VIDEO_FPS


class TransferMixin:
    # ---------- UI thread ----------
    def send_recording(self):
        if not self.connected or self.transfer_busy:
            return
        selected = self.selected_recording
        if selected is None:
            messagebox.showinfo("No recording", "Record or select a recording first.", parent=self)
            return
        wav = selected if selected.suffix.lower() == ".wav" else selected.with_suffix(".wav")
        if not wav.is_file():
            messagebox.showwarning("No audio file", f"Could not find {wav.name}.", parent=self)
            return
        video = None
        for ext in (".avi", ".mp4", ".mov", ".mkv"):
            candidate = wav.with_suffix(ext)
            if candidate.is_file():
                video = candidate
                break
        self.transfer_busy = True
        self.transfer_var.set("Preparing...")
        self.transfer_bar["value"] = 0
        self.refresh_primary()
        threading.Thread(target=self._prepare_and_send, args=(wav, video),
                         daemon=True).start()

    # ---------- worker thread ----------
    def _prepare_and_send(self, wav, video):
        try:
            paths = [wav]
            if video is not None:
                paths.append(self._transcode(video))
            future = asyncio.run_coroutine_threadsafe(self._send_files(paths), self.net_loop)
            future.result()
            self.net_events.put(("xfer_done", "Recording sent."))
        except Exception as exc:
            self.net_events.put(("xfer_error", f"Send failed: {exc}"))

    def _transcode(self, src):
        dst = src.with_name(src.stem + "_send.mp4")
        if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
            return dst
        cap = cv2.VideoCapture(str(src))
        if not cap.isOpened():
            raise RuntimeError("Could not open the video to prepare it.")
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if w <= 0 or h <= 0:
            cap.release()
            raise RuntimeError("The video has no readable frames.")
        total = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
        new_w = min(SEND_WIDTH, w)
        new_w -= new_w % 2
        new_h = int(h * new_w / w)
        new_h -= new_h % 2
        writer = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"),
                                 float(VIDEO_FPS), (new_w, new_h))
        if not writer.isOpened():
            cap.release()
            raise RuntimeError("Could not create the MP4 file (mp4v codec).")
        count = 0
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                writer.write(cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA))
                count += 1
                if count % 30 == 0:
                    self.net_events.put(("xfer", (f"Preparing video {min(100, 100 * count // total)}%",
                                                  min(1.0, count / total))))
        finally:
            cap.release()
            writer.release()
        return dst

    # ---------- network thread: sending ----------
    async def _send_files(self, paths):
        ch = self.files_channel
        if ch is None or ch.readyState != "open":
            raise RuntimeError("File channel is not open.")
        total = sum(p.stat().st_size for p in paths)
        sent = 0
        reported = 0
        for path in paths:
            role = "audio" if path.suffix.lower() == ".wav" else "video"
            ch.send(json.dumps({"type": "file_start", "name": path.name,
                                "size": path.stat().st_size, "role": role}))
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(FILE_CHUNK)
                    if not chunk:
                        break
                    while ch.bufferedAmount > 1_000_000:
                        await asyncio.sleep(0.01)
                        if ch.readyState != "open":
                            raise RuntimeError("Connection lost during transfer.")
                    ch.send(chunk)
                    sent += len(chunk)
                    if sent - reported >= 256 * 1024:
                        reported = sent
                        self.net_events.put(("xfer", (f"Sending {100 * sent // total}%",
                                                      sent / total)))
            ch.send(json.dumps({"type": "file_end", "name": path.name}))
        ch.send(json.dumps({"type": "files_done"}))
        while ch.bufferedAmount > 0 and ch.readyState == "open":
            await asyncio.sleep(0.05)

    # ---------- network thread: receiving ----------
    def rx_close(self):
        f = self.rx_file
        self.rx_file = None
        if f is not None:
            try:
                f.close()
            except Exception:
                pass

    def handle_file_message(self, raw):
        if isinstance(raw, bytes):
            if self.rx_file is not None:
                self.rx_file.write(raw)
                self.rx_got += len(raw)
                if self.rx_got - self.rx_reported >= 256 * 1024:
                    self.rx_reported = self.rx_got
                    frac = self.rx_got / max(1, self.rx_size)
                    self.net_events.put(("xfer", (f"Receiving {self.rx_role} {int(frac * 100)}%", frac)))
            return
        msg = json.loads(raw)
        kind = msg.get("type")
        if kind == "file_start":
            self.rx_close()
            if msg.get("role") == "audio":
                self.net_events.put(("rx_reset", None))
            folder = Path(self.recordings_dir) / "Received"
            folder.mkdir(parents=True, exist_ok=True)
            self.rx_path = folder / ("remote_" + Path(msg["name"]).name)
            self.rx_file = open(self.rx_path, "wb")
            self.rx_role = msg.get("role", "audio")
            self.rx_size = int(msg.get("size", 0))
            self.rx_got = 0
            self.rx_reported = 0
        elif kind == "file_end":
            path, role, size, got = self.rx_path, self.rx_role, self.rx_size, self.rx_got
            self.rx_close()
            if got != size:
                self.net_events.put(("xfer_error", f"Received {got} of {size} bytes for {role}."))
            else:
                self.net_events.put(("rx_file", (role, path)))
        elif kind == "files_done":
            self.net_events.put(("rx_done", None))