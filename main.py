import os
import sys
for stream in ("stdout", "stderr"):
    if getattr(sys, stream) is None:
        setattr(sys, stream, open(os.devnull, "w"))

import customtkinter as c
from ui import App

if __name__ == "__main__":
    c.set_appearance_mode("dark")
    app = App()
    app.iconbitmap(default=os.path.join(os.path.dirname(__file__), "app.ico"))
    if "--check" in sys.argv:
        app.withdraw()
        import faster_whisper, pyaudiowpatch, webrtcvad, numpy, soxr
        app.after(1200, app.close)
    app.mainloop()
