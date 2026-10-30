import sys
from tkinter import messagebox
import cv2
import sounddevice as sd
from cv2_enumerate_cameras import enumerate_cameras

class DevicesMixin:
    def refresh_devices(self):
        if self.camera_capture is not None or self.audio_stream is not None:
            messagebox.showinfo("Devices active", "Disable devices before refreshing.", parent=self)
            return
        self.microphone_devices.clear()
        self.camera_devices.clear()
        errors = []
        try:
            apis = sd.query_hostapis()
            for index, device in enumerate(sd.query_devices()):
                if device["max_input_channels"] > 0:
                    label = f"{device['name']} [{apis[device['hostapi']]['name']}, #{index}]"
                    self.microphone_devices[label] = index
        except Exception as exc:
            errors.append(f"Microphone discovery: {exc}")
        try:
            backend = (cv2.CAP_DSHOW if sys.platform == "win32" else
                       cv2.CAP_AVFOUNDATION if sys.platform == "darwin" else cv2.CAP_V4L2)
            for camera in enumerate_cameras(backend):
                label = f"{camera.name} [#{camera.index}]"
                self.camera_devices[label] = (camera.index, camera.backend)
        except Exception as exc:
            errors.append(f"Camera discovery: {exc}")
        microphones = list(self.microphone_devices)
        cameras = list(self.camera_devices)
        self.mic_combo["values"] = microphones
        self.camera_combo["values"] = cameras
        self.microphone.set(microphones[0] if microphones else "")
        self.camera.set(cameras[0] if cameras else "")
        self.status.set(f"Found {len(microphones)} audio input entries and {len(cameras)} cameras.")
        if errors:
            messagebox.showwarning("Discovery problems", "\n\n".join(errors), parent=self)

    def enable_devices(self):
        if self.is_recording:
            return
        self.disable_devices()
        camera = self.camera_devices.get(self.camera.get())
        microphone = self.microphone_devices.get(self.microphone.get())
        if camera is None or microphone is None:
            messagebox.showwarning("Select devices", "Select a camera and microphone.", parent=self)
            return
        try:
            self.camera_capture = cv2.VideoCapture(*camera)
            if not self.camera_capture.isOpened():
                raise RuntimeError("Could not open the selected camera.")
            self.camera_capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            self.camera_capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            self.sample_rate = int(sd.query_devices(microphone, "input")["default_samplerate"])
            sd.check_input_settings(device=microphone, channels=1,
                                    samplerate=self.sample_rate, dtype="int16")
            self.audio_stream = sd.InputStream(device=microphone, channels=1,
                samplerate=self.sample_rate, dtype="int16", callback=self.audio_callback)
            self.audio_stream.start()
            self.mic_combo.configure(state="disabled")
            self.camera_combo.configure(state="disabled")
            self.refresh_button.configure(state="disabled")
            self.enable_button.configure(state="disabled")
            self.update_camera()
            if self.camera_capture is not None:
                self.status.set("Camera and mic active locally. No media is being transmitted.")
        except Exception as exc:
            self.disable_devices()
            messagebox.showerror("Device access failed", str(exc), parent=self)

    def disable_devices(self):
        if self.is_recording:
            self.stop_recording(restart_audio=False)
        if self.camera_job is not None:
            self.after_cancel(self.camera_job)
            self.camera_job = None
        if self.camera_capture is not None:
            self.camera_capture.release()
            self.camera_capture = None
        if self.audio_stream is not None:
            try:
                self.audio_stream.close()
            except Exception:
                pass
            self.audio_stream = None
        self.latest_frame = None
        self.preview_image = None
        self.mic_level = 0.0
        self.draw_preview()
        self.mic_combo.configure(state="readonly")
        self.camera_combo.configure(state="readonly")
        self.refresh_button.configure(state="normal")
        self.enable_button.configure(state="normal")
        self.status.set("Camera and microphone disabled.")
    