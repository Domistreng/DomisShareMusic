import cv2
from PIL import Image, ImageTk

class CameraMixin:
    def update_camera(self):
        self.camera_job = None
        
        if not self.camera_capture:
            return
        
        check, frame = self.camera_capture.read()
        
        if not check:
            self.disable_devices()
            self.status.set(
                "Camera connection problem."
            )
            return
        
        self.latest_frame = frame
        
        if self.is_recording and self.video_writer:
            self.video_writer.write(frame)
            
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb_frame)
        
        width = max(1, self.preview.winfo_width() - 2)
        height = max(1, self.preview.winfo_height() - 2)
        
        image.thumbnail((width, height))
        
        self.preview_image = ImageTk.PhotoImage(image)
        
        self.preview.delete("all")
        self.preview.create_image(
            self.preview.winfo_width() // 2,
            self.preview.winfo_height() // 2,
            image = self.preview_image,
            anchor = "center"
        )
        
        self.camera_job = self.after(
            33,
            self.update_camera
        )