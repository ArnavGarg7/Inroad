"""The pop-up in the corner of the screen. Runs on its own, so it stays up after the daily run ends.

It is an ordinary window, not a Windows notification, so Do Not Disturb and notification settings
can't hide it. It uses only what ships with Python.
"""
import json
import sys
import tkinter as tk
import webbrowser

HOURS = 16  # closes itself before the next morning


def corner(root: tk.Tk) -> tuple[int, int]:
    """Bottom right of the usable screen, above the taskbar."""
    try:
        import ctypes
        from ctypes import wintypes
        area = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)
        return area.right, area.bottom
    except (ImportError, AttributeError, ValueError):
        return root.winfo_screenwidth(), root.winfo_screenheight()


def main() -> None:
    data = json.loads(sys.argv[1])
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-resolution screens
    except (ImportError, AttributeError, OSError):
        pass
    root = tk.Tk()
    root.title("Inroad")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    unit = max(1.0, root.winfo_fpixels("1i") / 96)

    def px(n: float) -> int:
        return round(n * unit)

    bg, ink, soft, accent = "#1b2220", "#eaf0ee", "#a3b1ac", "#62d3b8"
    root.configure(bg=accent)
    card = tk.Frame(root, bg=bg, padx=px(20), pady=px(16))
    card.pack(padx=(px(4), 0))

    def label(text, size, color, weight="normal", top=0):
        tk.Label(card, text=text, font=("Segoe UI", size, weight), fg=color, bg=bg, justify="left", anchor="w",
                 wraplength=px(340)).pack(fill="x", pady=(px(top), 0))

    def open_page(_=None):
        webbrowser.open(data["url"])
        root.destroy()

    label(data["title"], 13, ink, "bold")
    for line in data["lines"]:
        if line:
            label(line, 10, soft, top=6)
    row = tk.Frame(card, bg=bg)
    row.pack(fill="x", pady=(px(14), 0))
    look = {"font": ("Segoe UI", 10, "bold"), "relief": "flat", "bd": 0, "padx": px(16), "pady": px(6), "cursor": "hand2"}
    tk.Button(row, text="Open", command=open_page, bg=accent, fg="#0d1614", activebackground="#8be3cd", **look).pack(side="left")
    tk.Button(row, text="Dismiss", command=root.destroy, bg="#303a37", fg=ink, activebackground="#3d4946", activeforeground=ink,
              **look).pack(side="left", padx=(px(10), 0))
    root.update_idletasks()
    right, bottom = corner(root)
    root.geometry(f"+{right - root.winfo_reqwidth() - px(16)}+{bottom - root.winfo_reqheight() - px(16)}")

    def stay_on_top():
        root.attributes("-topmost", True)
        root.lift()
        root.after(60_000, stay_on_top)

    stay_on_top()
    root.after(HOURS * 3_600_000, root.destroy)
    root.bell()
    root.mainloop()


if __name__ == "__main__":
    main()
