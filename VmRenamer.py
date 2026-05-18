import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from vmrenamer_core import (
    APP_VERSION,
    CleanupResult,
    CleanupSelection,
    VmRenamerError,
    cleanup_folder,
    preview_cleanup,
    process_vm_folder,
    write_operation_log,
)


def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


def ask_name_and_mode(parent):
    dlg = tk.Toplevel(parent)
    dlg.title("Mode & New Name")
    dlg.geometry("320x210")
    dlg.resizable(False, False)
    dlg.update_idletasks()
    dlg.lift()
    dlg.attributes("-topmost", True)
    dlg.after_idle(lambda: dlg.attributes("-topmost", False))

    result = {"mode": None, "name": None}
    mode_var = tk.StringVar(value="rename")

    modes = ttk.LabelFrame(dlg, text="Mode")
    modes.pack(fill="x", padx=10, pady=(10, 5))
    ttk.Radiobutton(modes, text="Rename selected VM folder", variable=mode_var, value="rename").pack(
        anchor="w", padx=5, pady=2
    )
    ttk.Radiobutton(modes, text="Create a new copied VM folder", variable=mode_var, value="create").pack(
        anchor="w", padx=5, pady=2
    )

    name_frame = ttk.Frame(dlg)
    name_frame.pack(fill="x", padx=10, pady=5)
    ttk.Label(name_frame, text="New folder name:").pack(anchor="w")
    entry = ttk.Entry(name_frame)
    entry.pack(fill="x", pady=(2, 0))
    entry.focus_force()

    buttons = ttk.Frame(dlg)
    buttons.pack(fill="x", pady=18)

    def on_ok():
        name = entry.get().strip()
        if not name:
            messagebox.showerror("Error", "Name cannot be empty.", parent=dlg)
            return
        result["mode"] = mode_var.get()
        result["name"] = name
        dlg.destroy()

    ttk.Button(buttons, text="OK", command=on_ok).pack(side="left", expand=True, padx=10)
    ttk.Button(buttons, text="Cancel", command=dlg.destroy).pack(side="right", expand=True, padx=10)

    dlg.grab_set()
    dlg.wait_window()
    return result["mode"], result["name"]


def show_cleanup_dialog(parent, folder_path):
    folder = Path(folder_path)
    subfolders = sorted(p.name for p in folder.iterdir() if p.is_dir())

    dlg = tk.Toplevel(parent)
    dlg.title("Cleanup Options")
    dlg.geometry("380x430")
    dlg.update_idletasks()
    dlg.lift()
    dlg.attributes("-topmost", True)
    dlg.after_idle(lambda: dlg.attributes("-topmost", False))

    log_var = tk.BooleanVar(value=False)
    scoreboard_var = tk.BooleanVar(value=False)
    folder_vars = {name: tk.BooleanVar(value=False) for name in subfolders}

    files_frame = ttk.LabelFrame(dlg, text="Delete files")
    files_frame.pack(fill="x", padx=10, pady=5)
    ttk.Checkbutton(files_frame, text="*.log files", variable=log_var).pack(anchor="w", padx=5, pady=2)
    ttk.Checkbutton(files_frame, text="*.scoreboard files", variable=scoreboard_var).pack(anchor="w", padx=5, pady=2)

    folders_frame = ttk.LabelFrame(dlg, text="Delete folders")
    folders_frame.pack(fill="both", expand=True, padx=10, pady=5)
    for name, var in folder_vars.items():
        ttk.Checkbutton(folders_frame, text=name, variable=var).pack(anchor="w", padx=5, pady=1)

    cleanup_result = {"value": CleanupResult()}
    buttons = ttk.Frame(dlg)
    buttons.pack(fill="x", pady=10)

    def selected_cleanup():
        return CleanupSelection(
            delete_logs=log_var.get(),
            delete_scoreboards=scoreboard_var.get(),
            folders=[name for name, var in folder_vars.items() if var.get()],
        )

    def on_cleanup():
        selection = selected_cleanup()
        files, folders = preview_cleanup(folder, selection)
        total = len(files) + len(folders)
        if total == 0:
            dlg.destroy()
            return

        ok = messagebox.askyesno(
            "Confirm cleanup",
            f"Delete {len(files)} file(s) and {len(folders)} folder(s)?\n\nThis cannot be undone.",
            parent=dlg,
        )
        if not ok:
            return

        cleanup_result["value"] = cleanup_folder(folder, selection)
        dlg.destroy()

    ttk.Button(buttons, text="Delete Selected", command=on_cleanup).pack(side="left", expand=True, padx=10)
    ttk.Button(buttons, text="Skip", command=dlg.destroy).pack(side="right", expand=True, padx=10)

    dlg.grab_set()
    dlg.wait_window()
    return cleanup_result["value"]


def run_with_progress(parent, source, new_name, mode):
    events = queue.Queue()
    result_holder = {"result": None, "error": None}

    progress = tk.Toplevel(parent)
    progress.title(f"VmRenamer {APP_VERSION}")
    progress.geometry("540x120")
    progress.resizable(False, False)
    progress.update_idletasks()
    progress.lift()
    progress.attributes("-topmost", True)
    progress.after_idle(lambda: progress.attributes("-topmost", False))

    label = ttk.Label(progress, text="Preparing")
    label.pack(fill="x", padx=12, pady=(14, 5))
    bar = ttk.Progressbar(progress, length=510, mode="determinate")
    bar.pack(padx=12, pady=(0, 12))

    def progress_callback(count, total, current):
        events.put(("progress", count, total, current))

    def worker():
        try:
            result_holder["result"] = process_vm_folder(source, new_name, mode, progress_callback)
        except Exception as exc:
            result_holder["error"] = exc
        finally:
            events.put(("done",))

    threading.Thread(target=worker, daemon=True).start()

    def poll():
        try:
            while True:
                event = events.get_nowait()
                if event[0] == "progress":
                    _, count, total, current = event
                    bar["maximum"] = total
                    bar["value"] = count
                    label.config(text=f"{current} ({count}/{total})")
                elif event[0] == "done":
                    progress.destroy()
                    return
        except queue.Empty:
            progress.after(75, poll)

    poll()
    parent.wait_window(progress)

    if result_holder["error"]:
        raise result_holder["error"]
    return result_holder["result"]


def rename_folder_and_files(root):
    source = filedialog.askdirectory(title="Select folder to process")
    if not source:
        return

    mode, new_name = ask_name_and_mode(root)
    if not new_name:
        return

    try:
        result = run_with_progress(root, source, new_name, mode)
    except VmRenamerError as exc:
        messagebox.showerror("Cannot process folder", str(exc), parent=root)
        return
    except Exception as exc:
        messagebox.showerror("Error", str(exc), parent=root)
        return

    cleanup = show_cleanup_dialog(root, result.target)
    log_path = write_operation_log(result, cleanup)

    failures = len(result.failures) + len(cleanup.failures)
    details = [
        f"Folder processed as '{result.new_name}' ({result.mode}).",
        f"Log written to: {log_path}",
    ]
    if failures:
        details.append(f"{failures} issue(s) were recorded in the log.")

    messagebox.showinfo("Done", "\n".join(details), parent=root)


def main():
    root = tk.Tk()
    root.title(f"VmRenamer {APP_VERSION}")

    root._icon_images = []

    def set_png_icon(path):
        image = tk.PhotoImage(file=path)
        root._icon_images.append(image)
        root.iconphoto(True, image)

    for icon_file, setter in (
        ("m.ico", lambda path: root.iconbitmap(path)),
        ("m.png", set_png_icon),
    ):
        try:
            path = resource_path(icon_file)
            if os.path.exists(path):
                setter(path)
        except Exception as exc:
            print(f"Could not load {icon_file}: {exc}")

    root.withdraw()
    rename_folder_and_files(root)


if __name__ == "__main__":
    main()
