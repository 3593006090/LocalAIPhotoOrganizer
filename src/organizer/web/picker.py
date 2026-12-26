"""A dedicated process keeps Tk on the main thread and out of the HTTP service."""
import tkinter as tk
from tkinter import filedialog


if __name__=="__main__":
    root=tk.Tk()
    root.withdraw()
    root.attributes("-topmost",True)
    try:
        selected = filedialog.askdirectory(parent=root,title="请选择本地文件夹",mustexist=True)
        # Tk may return an empty tuple when the Windows dialog is dismissed.
        if isinstance(selected, str) and selected:
            print(selected)
    finally:
        root.destroy()
