"""Desktop controls for the local Trading Echo scanner and Discord bot."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable if FROZEN else __file__).resolve().parent
APP_DIR = Path(os.environ.get("TRADING_ECHO_DATA_DIR", APP_DIR)).resolve()
SERVICES = {"scanner": "Market scanner", "bot": "Discord bot"}


def worker_command(service):
    entry = [] if FROZEN else [str(Path(__file__).resolve())]
    return [sys.executable, *entry, "--worker", service]


def run_worker(service):
    # Windowed Windows executables start with no standard output handles.
    with (APP_DIR / f"desktop-{service}.log").open("a", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            if service == "scanner":
                from live_scanner import main
            else:
                from discord_bot import main
            main()
        except SystemExit as error:
            if isinstance(error.code, str):
                print(error.code)
            raise
        except ModuleNotFoundError as error:
            print(f"{SERVICES[service]} could not start. Missing Python module: {error.name or 'unknown'}")
            raise SystemExit(1) from None
        except Exception as error:
            print(f"{SERVICES[service]} failed ({type(error).__name__}).")
            raise SystemExit(1) from None
        finally:
            sys.stdout = sys.stderr = None


def window():
    import tkinter as tk
    from tkinter import messagebox, ttk
    from tkinter.scrolledtext import ScrolledText

    root = tk.Tk()
    root.title("Trading Echo")
    root.geometry("750x500")
    root.minsize(560, 360)
    panel = ttk.Frame(root, padding=20)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text="Trading Echo", font=("Segoe UI", 21, "bold")).pack(anchor="w")
    controls = ttk.Frame(panel, padding=(0, 12))
    controls.pack(fill="x")
    tabs = ttk.Notebook(panel)
    tabs.pack(fill="both", expand=True)
    processes = {}
    logs = {}
    positions = {}
    states = {}
    starts = {}
    stops = {}

    def start(service):
        try:
            path = APP_DIR / f"desktop-{service}.log"
            path.write_text("", encoding="utf-8")
            logs[service].configure(state="normal")
            logs[service].delete("1.0", "end")
            logs[service].configure(state="disabled")
            positions[service] = 0
            processes[service] = subprocess.Popen(
                worker_command(service), cwd=APP_DIR,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdin=subprocess.DEVNULL,
            )
        except OSError as error:
            messagebox.showerror("Trading Echo", f"Unable to start {SERVICES[service]} ({type(error).__name__}).")
        update_row(service)

    def stop(service):
        process = processes.get(service)
        if process is not None and process.poll() is None:
            process.terminate()
            states[service].set("Stopping")
            stops[service].state(["disabled"])

    def update_row(service):
        process = processes.get(service)
        status = process.poll() if process else None
        running = process is not None and status is None
        if not running:
            states[service].set(f"Exited ({status})" if status not in {0, None, -15} else "Stopped")
        elif states[service].get() != "Stopping":
            states[service].set("Running")
        starts[service].state(["disabled"] if running else ["!disabled"])
        stops[service].state(["!disabled"] if states[service].get() == "Running" else ["disabled"])

    def refresh():
        for service in SERVICES:
            update_row(service)
            try:
                with (APP_DIR / f"desktop-{service}.log").open("rb") as log:
                    log.seek(0, os.SEEK_END)
                    length = log.tell()
                    log.seek(max(positions[service] if positions[service] <= length else 0, length - 65536))
                    data = log.read(65536).decode("utf-8", errors="replace")
                    positions[service] = log.tell()
            except OSError:
                continue
            if data:
                view = logs[service]
                view.configure(state="normal")
                view.insert("end", data)
                lines = int(view.index("end-1c").split(".")[0])
                if lines > 1000:
                    view.delete("1.0", f"{lines - 1000}.0")
                view.see("end")
                view.configure(state="disabled")
        root.after(500, refresh)

    def edit_settings():
        path = APP_DIR / ".env"
        try:
            if not path.exists():
                template = Path(__file__).with_name(".env.example")
                path.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
            if os.name == "nt":
                subprocess.Popen(["notepad.exe", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError:
            messagebox.showerror("Trading Echo", "Unable to open .env in a local editor.")

    for row, (service, label) in enumerate(SERVICES.items()):
        states[service] = tk.StringVar(value="Stopped")
        ttk.Label(controls, text=label, width=19).grid(row=row, column=0, sticky="w")
        ttk.Label(controls, textvariable=states[service], width=14).grid(row=row, column=1, sticky="w")
        starts[service] = ttk.Button(controls, text="Start", command=lambda name=service: start(name))
        starts[service].grid(row=row, column=2, padx=4, pady=3)
        stops[service] = ttk.Button(controls, text="Stop", command=lambda name=service: stop(name))
        stops[service].grid(row=row, column=3, padx=4, pady=3)
        logs[service] = ScrolledText(tabs, state="disabled", wrap="word", font=("Consolas", 10))
        tabs.add(logs[service], text=label)
        positions[service] = 0

    ttk.Button(controls, text="Edit settings", command=edit_settings).grid(row=0, column=4, padx=(14, 0))

    def close():
        running = [process for process in processes.values() if process.poll() is None]
        if running and not messagebox.askyesno("Exit Trading Echo?", "Exit and stop the running services?"):
            return
        for process in running:
            process.terminate()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    refresh()
    root.mainloop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=SERVICES)
    args = parser.parse_args()
    os.chdir(APP_DIR)
    if args.worker:
        run_worker(args.worker)
    else:
        window()


if __name__ == "__main__":
    main()
