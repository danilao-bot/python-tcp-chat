"""
gui.py - Tkinter desktop GUI for the multi-user TCP chat client.

Displays live TCP connection state (status, remote endpoint, local socket),
online users, and groups. Supports group creation/joining and 1-to-1 or
1-to-2+ direct messaging over a newline-delimited JSON TCP stream.
"""

from __future__ import annotations

import argparse
import os
import queue
import socket
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext
from typing import Any

from src.protocol import FrameBuffer, encode_message


class ChatGuiApp:
    """Tkinter GUI client wrapping a non-blocking background TCP receiver."""

    def __init__(self, root: tk.Tk, default_host: str = "127.0.0.1", default_port: int = 5000, default_user: str = "") -> None:
        self.root = root
        self.root.title("TCP Multi-User Chat")
        self.root.geometry("880x580")
        self.root.minsize(720, 480)

        self._sock: socket.socket | None = None
        self._running = threading.Event()
        self._send_lock = threading.Lock()
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()

        self.username: str | None = None
        self.active_group = "general"
        self.dm_targets: list[str] = []
        self._groups_data: dict[str, list[str]] = {}
        self._users_data: list[str] = []

        self._build_ui(default_host, default_port, default_user)
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", False))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(50, self._poll_events)

    def _build_ui(self, default_host: str, default_port: int, default_user: str) -> None:
        # Top connection bar
        conn_frame = tk.Frame(self.root, padx=10, pady=8, bg="#f3f4f6", relief=tk.GROOVE, bd=1)
        conn_frame.pack(fill=tk.X)

        tk.Label(conn_frame, text="Host:", bg="#f3f4f6").pack(side=tk.LEFT)
        self.host_var = tk.StringVar(value=default_host)
        self.host_entry = tk.Entry(conn_frame, textvariable=self.host_var, width=16)
        self.host_entry.pack(side=tk.LEFT, padx=(4, 10))

        tk.Label(conn_frame, text="Port:", bg="#f3f4f6").pack(side=tk.LEFT)
        self.port_var = tk.StringVar(value=str(default_port))
        self.port_entry = tk.Entry(conn_frame, textvariable=self.port_var, width=6)
        self.port_entry.pack(side=tk.LEFT, padx=(4, 10))

        tk.Label(conn_frame, text="Username:", bg="#f3f4f6").pack(side=tk.LEFT)
        self.user_var = tk.StringVar(value=default_user)
        self.user_entry = tk.Entry(conn_frame, textvariable=self.user_var, width=14)
        self.user_entry.pack(side=tk.LEFT, padx=(4, 10))

        self.connect_btn = tk.Button(conn_frame, text="Connect", width=11, command=self._toggle_connection)
        self.connect_btn.pack(side=tk.LEFT, padx=(0, 12))

        self.status_label = tk.Label(conn_frame, text="Disconnected", fg="#b91c1c", bg="#f3f4f6", font=("Segoe UI", 9, "bold"))
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Main split area
        main_pane = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, sashwidth=5)
        main_pane.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

        # Left sidebar: Groups & Users
        sidebar = tk.Frame(main_pane, width=240)
        main_pane.add(sidebar, minsize=210)

        tk.Label(sidebar, text="Groups (click to chat)", font=("Segoe UI", 9, "bold")).pack(anchor=tk.W)
        self.group_list = tk.Listbox(sidebar, height=8, exportselection=False)
        self.group_list.pack(fill=tk.X, pady=(2, 4))
        self.group_list.bind("<<ListboxSelect>>", self._on_select_group)

        grp_ctrl = tk.Frame(sidebar)
        grp_ctrl.pack(fill=tk.X, pady=(0, 8))
        self.new_group_var = tk.StringVar()
        tk.Entry(grp_ctrl, textvariable=self.new_group_var, width=12).pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Button(grp_ctrl, text="Create", command=self._create_group).pack(side=tk.LEFT, padx=2)
        tk.Button(grp_ctrl, text="Join", command=self._join_selected_group).pack(side=tk.LEFT, padx=2)
        tk.Button(grp_ctrl, text="Leave", command=self._leave_selected_group).pack(side=tk.LEFT)

        tk.Label(sidebar, text="Online Users (select 1 or 2+ for DM)", font=("Segoe UI", 9, "bold")).pack(anchor=tk.W, pady=(6, 0))
        self.user_list = tk.Listbox(sidebar, selectmode=tk.MULTIPLE, exportselection=False)
        self.user_list.pack(fill=tk.BOTH, expand=True, pady=(2, 4))

        dm_btn_row = tk.Frame(sidebar)
        dm_btn_row.pack(fill=tk.X)
        tk.Button(dm_btn_row, text="DM Selected", command=self._start_dm_with_selected).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        tk.Button(dm_btn_row, text="Use Group", command=self._switch_to_group_mode).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(2, 0))

        # Right panel: Chat display & input
        chat_frame = tk.Frame(main_pane)
        main_pane.add(chat_frame, minsize=420)

        self.target_label = tk.Label(chat_frame, text="Target: Group #general", anchor=tk.W, font=("Segoe UI", 9, "bold"), fg="#1d4ed8")
        self.target_label.pack(fill=tk.X, pady=(0, 4))

        self.chat_log = scrolledtext.ScrolledText(chat_frame, state=tk.DISABLED, wrap=tk.WORD, font=("Consolas", 10))
        self.chat_log.pack(fill=tk.BOTH, expand=True)
        self.chat_log.tag_configure("system", foreground="#4b5563")
        self.chat_log.tag_configure("error", foreground="#b91c1c")
        self.chat_log.tag_configure("dm", foreground="#7c3aed")
        self.chat_log.tag_configure("group", foreground="#111827")

        input_row = tk.Frame(chat_frame, pady=6)
        input_row.pack(fill=tk.X)
        self.msg_var = tk.StringVar()
        self.msg_entry = tk.Entry(input_row, textvariable=self.msg_var, font=("Segoe UI", 10))
        self.msg_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.msg_entry.bind("<Return>", lambda _e: self._send_chat_message())

        self.send_btn = tk.Button(input_row, text="Send", width=10, command=self._send_chat_message)
        self.send_btn.pack(side=tk.LEFT)

    def _toggle_connection(self) -> None:
        if self._running.is_set():
            self._disconnect(send_quit=True)
        else:
            self._connect()

    def _connect(self) -> None:
        host = self.host_var.get().strip()
        port_raw = self.port_var.get().strip()
        username = self.user_var.get().strip()

        if not host or not username:
            messagebox.showerror("Missing Fields", "Host and Username are required.")
            return
        try:
            port = int(port_raw)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Port", "Port must be an integer between 1 and 65535.")
            return

        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((host, port))
            sock.settimeout(None)
        except OSError as exc:
            messagebox.showerror("Connection Failed", f"Could not connect to {host}:{port}\n{exc}")
            return

        self._sock = sock
        self._running.set()
        local_ip, local_port = sock.getsockname()
        self.status_label.config(text=f"Connected: {local_ip}:{local_port} -> {host}:{port}", fg="#15803d")
        self.connect_btn.config(text="Disconnect")
        self._set_conn_inputs(tk.DISABLED)

        self._send_frame({"type": "register", "username": username})
        threading.Thread(target=self._receive_loop, daemon=True).start()

    def _disconnect(self, send_quit: bool = False) -> None:
        if send_quit and self._sock is not None:
            self._send_frame({"type": "quit"})
        self._running.clear()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

        self.username = None
        self.dm_targets = []
        self.status_label.config(text="Disconnected", fg="#b91c1c")
        self.connect_btn.config(text="Connect")
        self._set_conn_inputs(tk.NORMAL)
        self.group_list.delete(0, tk.END)
        self.user_list.delete(0, tk.END)
        self._update_target_label()

    def _set_conn_inputs(self, state: str) -> None:
        self.host_entry.config(state=state)
        self.port_entry.config(state=state)
        self.user_entry.config(state=state)

    def _send_frame(self, payload: dict[str, Any]) -> None:
        if self._sock is None or not self._running.is_set():
            return
        data = encode_message(payload)
        with self._send_lock:
            try:
                self._sock.sendall(data)
            except OSError as exc:
                self._events.put(("disconnected", f"Send failed: {exc}"))

    def _receive_loop(self) -> None:
        assert self._sock is not None
        buffer = FrameBuffer()
        while self._running.is_set():
            try:
                chunk = self._sock.recv(4096)
            except OSError as exc:
                if self._running.is_set():
                    self._events.put(("disconnected", f"Socket error: {exc}"))
                return
            if not chunk:
                if self._running.is_set():
                    self._events.put(("disconnected", "Server closed the connection."))
                return
            for msg, err in buffer.feed(chunk):
                if err:
                    self._events.put(("log", (f"[protocol error] {err}", "error")))
                elif msg:
                    self._events.put(("message", msg))

    def _poll_events(self) -> None:
        while not self._events.empty():
            kind, payload = self._events.get_nowait()
            if kind == "disconnected":
                self._append_log(f"[system] {payload}", "system")
                self._disconnect(send_quit=False)
            elif kind == "log":
                text, tag = payload
                self._append_log(text, tag)
            elif kind == "message":
                self._handle_server_message(payload)
        self.root.after(50, self._poll_events)

    def _handle_server_message(self, msg: dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "welcome":
            self.username = msg.get("username")
            self._append_log(f"[system] {msg.get('message')}", "system")
            self._refresh_lists(msg.get("users", []), msg.get("groups", {}))
        elif mtype == "state":
            self._refresh_lists(msg.get("users", []), msg.get("groups", {}))
        elif mtype == "group_msg":
            line = f"[{msg.get('ts')}] #{msg.get('group')} <{msg.get('sender')}> {msg.get('text')}"
            self._append_log(line, "group")
        elif mtype == "dm":
            targets = ", ".join(msg.get("targets", []))
            line = f"[{msg.get('ts')}] [DM -> {targets}] <{msg.get('sender')}> {msg.get('text')}"
            self._append_log(line, "dm")
        elif mtype == "system":
            self._append_log(f"[system] {msg.get('text')}", "system")
        elif mtype == "error":
            code = msg.get("code")
            self._append_log(f"[error:{code}] {msg.get('message')}", "error")
            if code in ("INVALID_USERNAME", "USERNAME_TAKEN"):
                self._disconnect(send_quit=False)

    def _refresh_lists(self, users: list[str], groups: dict[str, list[str]]) -> None:
        self._users_data = users
        self._groups_data = groups

        self.user_list.delete(0, tk.END)
        for user in users:
            suffix = " (you)" if user == self.username else ""
            self.user_list.insert(tk.END, f"{user}{suffix}")

        self.group_list.delete(0, tk.END)
        for gname, members in groups.items():
            joined = "*" if self.username in members else " "
            self.group_list.insert(tk.END, f"{joined} #{gname} ({len(members)})")

    def _selected_group_name(self) -> str | None:
        sel = self.group_list.curselection()
        if not sel:
            return None
        raw = self.group_list.get(sel[0])
        return raw.split("#", 1)[1].split(" ", 1)[0]

    def _on_select_group(self, _event: tk.Event) -> None:
        gname = self._selected_group_name()
        if gname:
            self.active_group = gname
            self.dm_targets = []
            self._update_target_label()

    def _create_group(self) -> None:
        name = self.new_group_var.get().strip()
        if not name:
            return
        self._send_frame({"type": "group_create", "group": name})
        self.active_group = name.lower()
        self.dm_targets = []
        self.new_group_var.set("")
        self._update_target_label()

    def _join_selected_group(self) -> None:
        gname = self._selected_group_name()
        if gname:
            self._send_frame({"type": "group_join", "group": gname})
            self.active_group = gname
            self.dm_targets = []
            self._update_target_label()

    def _leave_selected_group(self) -> None:
        gname = self._selected_group_name()
        if gname:
            self._send_frame({"type": "group_leave", "group": gname})
            if self.active_group == gname:
                self.active_group = "general"
                self._update_target_label()

    def _start_dm_with_selected(self) -> None:
        indices = self.user_list.curselection()
        chosen = []
        for idx in indices:
            name = self._users_data[idx]
            if name != self.username:
                chosen.append(name)
        if not chosen:
            messagebox.showinfo("Select Users", "Select 1 or more other online users for a direct message.")
            return
        self.dm_targets = chosen
        self._update_target_label()

    def _switch_to_group_mode(self) -> None:
        self.dm_targets = []
        self._update_target_label()

    def _update_target_label(self) -> None:
        if self.dm_targets:
            self.target_label.config(text=f"Target: DM -> {', '.join(self.dm_targets)}", fg="#7c3aed")
        else:
            self.target_label.config(text=f"Target: Group #{self.active_group}", fg="#1d4ed8")

    def _send_chat_message(self) -> None:
        if not self._running.is_set():
            messagebox.showwarning("Not Connected", "Connect to a server before sending messages.")
            return
        text = self.msg_var.get().strip()
        if not text:
            return
        if self.dm_targets:
            self._send_frame({"type": "dm", "targets": self.dm_targets, "text": text})
        else:
            self._send_frame({"type": "group_msg", "group": self.active_group, "text": text})
        self.msg_var.set("")

    def _append_log(self, text: str, tag: str) -> None:
        self.chat_log.config(state=tk.NORMAL)
        self.chat_log.insert(tk.END, text + "\n", tag)
        self.chat_log.see(tk.END)
        self.chat_log.config(state=tk.DISABLED)

    def _on_close(self) -> None:
        self._disconnect(send_quit=True)
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="Tkinter TCP Chat GUI Client")
    parser.add_argument("--host", default=os.getenv("CHAT_HOST", "127.0.0.1"), help="Server IP or hostname")
    parser.add_argument("--port", type=int, default=int(os.getenv("CHAT_PORT", "5000")), help="Server TCP port")
    parser.add_argument("--username", default="", help="Optional pre-filled username")
    args = parser.parse_args()

    root = tk.Tk()
    ChatGuiApp(root, default_host=args.host, default_port=args.port, default_user=args.username)
    root.mainloop()


if __name__ == "__main__":
    main()
