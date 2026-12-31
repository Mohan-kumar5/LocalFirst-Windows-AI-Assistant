"""Opt-in Windows floating Hover launcher. No screen capture or system input.

Run manually with python seyvi_native_launcher.py after starting Hover.
This early native component intentionally opens the existing unified browser
chat; it is not a second conversation, a capture session or a native agent.
"""
import argparse
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path

APP_URL = "http://127.0.0.1:8765/"
IDLE_W = 48
OPEN_W = 148
HEIGHT = 48

@dataclass(frozen=True)
class WorkArea:
    left: int
    top: int
    right: int
    bottom: int

    def __post_init__(self):
        if self.right <= self.left or self.bottom <= self.top:
            raise ValueError("Invalid work area")

def place(area, width, height, x=None, y=None):
    """Clamp into a work area. Coordinates and sizes share the Tk pixel space."""
    if width <= 0 or height <= 0:
        raise ValueError("Invalid overlay dimensions")
    x=area.right-width-16 if x is None else x
    y=area.top+16 if y is None else y
    return max(area.left,min(x,max(area.left,area.right-width))),max(area.top,min(y,max(area.top,area.bottom-height)))

def open_chat(opener=None):
    """Only called by an explicit user button, only opens the existing loopback UI."""
    try:return bool((opener or webbrowser.open)(APP_URL,new=1,autoraise=True))
    except (webbrowser.Error,OSError):return False

class Launcher:
    def __init__(self, root, tk):
        self.root=root;self.tk=tk;self.expanded=False
        self.drag_origin=None
        root.title("Hover • launcher only")
        root.resizable(False,False)
        root.attributes("-topmost",True)
        root.overrideredirect(True)
        root.configure(bg="#151b27")
        root.bind("<Escape>",lambda _:self.close())
        root.bind("<ButtonPress-1>",self.press,add="+")
        root.bind("<B1-Motion>",self.drag,add="+")
        root.bind("<ButtonRelease-1>",self.release,add="+")
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.panel=tk.Frame(root,bg="#151b27",highlightthickness=1,highlightbackground="#4c6696")
        self.panel.pack(fill="both",expand=True)
        # Exact user-selected local artwork, no remote images or old face.
        # Tk PNG display is optional; missing asset has a neutral text fallback.
        self.icon=None
        try:
            self.source_icon=tk.PhotoImage(file=str(Path(__file__).with_name("hover-logo.png")))
            self.icon=self.source_icon.subsample(16,16)
        except (tk.TclError,OSError):
            self.source_icon=None
        image_options={"image":self.icon} if self.icon is not None else {"text":"H","fg":"#e9f0ff"}
        self.face=tk.Button(self.panel,command=self.toggle,**image_options,
                            bg="#151b27",activebackground="#263652",relief="flat",bd=0,highlightthickness=0)
        self.face.place(x=4,y=4,width=38,height=38)
        self.open_button=tk.Button(self.panel,text="Open",command=self.open,
                                   bg="#263652",fg="#e9f0ff",activebackground="#395070",activeforeground="white",relief="flat",bd=0)
        self.close_button=tk.Button(self.panel,text="×",command=self.close,
                                   bg="#302633",fg="#f4d8db",activebackground="#553441",activeforeground="white",relief="flat",bd=0)
        self.face.bind("<Button-3>",lambda _:self.close())
        self.render(initial=True)
    def area(self):
        # Tk's own coordinates avoid mixing raw Win32 physical pixels with logical Tk sizes.
        return WorkArea(0,0,self.root.winfo_screenwidth(),self.root.winfo_screenheight())
    def render(self,initial=False):
        width=OPEN_W if self.expanded else IDLE_W
        x,y=place(self.area(),width,HEIGHT,None if initial else self.root.winfo_x(),None if initial else self.root.winfo_y())
        self.root.geometry(f"{width}x{HEIGHT}+{x}+{y}")
        if self.expanded:
            self.open_button.place(x=49,y=6,width=58,height=34)
            self.close_button.place(x=113,y=6,width=28,height=34)
        else:
            self.open_button.place_forget()
            self.close_button.place_forget()
    def toggle(self):
        self.expanded=not self.expanded;self.render()
    def open(self):
        if not open_chat():
            self.open_button.configure(text="Retry")
    def close(self):
        self.root.destroy()
    def press(self,event):
        # Drag only from empty panel/window, not from buttons; no OS input synthesis.
        if event.widget not in (self.root,self.panel):return
        self.drag_origin=(event.x_root,event.y_root,self.root.winfo_x(),self.root.winfo_y())
    def drag(self,event):
        if self.drag_origin is None:return
        ox,oy,wx,wy=self.drag_origin
        width=OPEN_W if self.expanded else IDLE_W
        x,y=place(self.area(),width,HEIGHT,wx+event.x_root-ox,wy+event.y_root-oy)
        self.root.geometry(f"{width}x{HEIGHT}+{x}+{y}")
    def release(self,_):
        self.drag_origin=None

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.parse_args(argv)
    if sys.platform!="win32":
        print("Native Hover launcher is Windows-only; no desktop action performed.",file=sys.stderr)
        return 2
    try:
        import tkinter as tk
    except ImportError:
        print("Tkinter unavailable; start the existing browser UI instead.",file=sys.stderr)
        return 2
    try:
        root=tk.Tk()
        Launcher(root,tk)
        root.mainloop()
    except tk.TclError:
        print("Native launcher could not initialize; no capture or control started.",file=sys.stderr)
        return 2
    return 0

if __name__=="__main__":raise SystemExit(main())
