"""The confirmation window of the bridge, in a process of its own (see bridge.plc.DesktopApprover).

Reads one line {"request": {...}, "timeout": seconds} on stdin, and closes when stdin ends (decided elsewhere); prints {"allow": true|false, "scope", "minutes"}.
Standard library only, so it runs with python -I. Deny has the focus; Esc, closing the window, or no
answer within the time deny.
"""
import json
import sys
import threading


def show(request, timeout, elsewhere=lambda: False):
    import tkinter as tk
    decision = {"allow": False, "scope": "once", "minutes": 0}
    root = tk.Tk()
    root.title("plc-coding: confirm an action on a real PLC or network")
    root.attributes("-topmost", True)
    verb = {"download": "Download to", "write": "Write to", "scan": "Scan"}.get(request.get("action"), "Act on")
    title = f"{verb} the {request.get('target', 'real PLC')} at {request['address']}?"
    freed = {"opcua-auto": "OPC UA", "s7-auto": "S7"}.get(request.get("action"))
    if freed:
        title = f"Stop confirming {freed} writes to {request['target']}?"
    tk.Label(root, text=title,
             font=("Segoe UI", 12, "bold")).pack(padx=16, pady=(16, 8), anchor="w")
    lines = request.get("command") or "\n".join(f"{k}: {v}" for k, v in request.items())
    height = min(max(lines.count("\n") + 1, 3), 20)
    text = tk.Text(root, width=96, height=height, font=("Consolas", 10), wrap="word", relief="solid", borderwidth=1)
    text.insert("1.0", lines)
    text.configure(state="disabled")
    text.pack(padx=16, pady=4, fill="both", expand=True)
    session = tk.BooleanVar(value=False)
    if request.get("action") == "write":
        tk.Checkbutton(root, text="also allow further writes on this connection for 10 minutes",
                       variable=session).pack(padx=16, pady=(4, 0), anchor="w")
    tk.Label(root, text=f"No answer within {timeout // 60} minutes denies.", fg="#666").pack(padx=16, anchor="w")

    def allow():
        decision.update(allow=True, scope="session" if session.get() else "once", minutes=10 if session.get() else 0)
        root.destroy()

    buttons = tk.Frame(root)
    buttons.pack(padx=16, pady=12, anchor="e")
    deny_button = tk.Button(buttons, text="Deny", width=12, command=root.destroy)
    deny_button.pack(side="right", padx=4)
    tk.Button(buttons, text="Allow", width=12, command=allow).pack(side="right", padx=4)
    root.bind("<Escape>", lambda event: root.destroy())
    root.after(int(timeout * 1000), root.destroy)
    root.after(100, lambda: (root.lift(), root.focus_force(), deny_button.focus_set()))

    def look():  # answered in the editor: this window has nothing left to ask
        if elsewhere():
            root.destroy()
        else:
            root.after(200, look)

    root.after(200, look)
    root.mainloop()
    return decision


def main():
    asked = json.loads(sys.stdin.readline() or "{}")
    ended = threading.Event()  # Tk stays in this thread; the other one only waits for the end of stdin
    threading.Thread(target=lambda: (sys.stdin.read(), ended.set()), daemon=True).start()
    decision = show(asked.get("request", {}), int(asked.get("timeout", 300)), ended.is_set)
    print(json.dumps(decision), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
