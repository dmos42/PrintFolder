#!/usr/bin/env python3
"""PrintFolder - interface graphique moderne (tkinter) pour imprimer les fichiers coches d'un dossier."""

import hashlib
import json
import os
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from print_selector import file_info, gather_entries, send_to_printer, sort_files

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

UNCHECKED = "☐"
CHECKED = "☑"

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "printfolder")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
HISTORY_FILE = os.path.join(CONFIG_DIR, "history.json")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".ico"}
TEXT_EXTS = {".txt", ".md", ".py", ".json", ".csv", ".xml", ".html", ".css", ".js",
             ".log", ".yml", ".yaml", ".ini", ".cfg", ".sh", ".bat", ".c", ".cpp", ".h"}
PDF_EXTS = {".pdf"}


def load_config():
    defaults = {
        "theme": "clair",
        "sort": "nom",
        "recent_dirs": [],
        "window_geometry": "1100x700",
    }
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
        for k, v in defaults.items():
            cfg.setdefault(k, v)
        return cfg
    except (OSError, json.JSONDecodeError):
        return defaults


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def load_history():
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"impressions": [], "recent_dirs": []}


def save_history(hist):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist, f, indent=2, ensure_ascii=False)


def md5_of(path, chunk=65536):
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()
    except OSError:
        return ""


def find_duplicates(files):
    by_hash = {}
    for f in files:
        digest = md5_of(f)
        if digest:
            by_hash.setdefault(digest, []).append(f)
    return {h: paths for h, paths in by_hash.items() if len(paths) > 1}


def make_thumbnail(path, max_size=180):
    """Crée une miniature PhotoImage depuis un fichier image, ou None."""
    if not HAS_PIL:
        return None
    try:
        img = Image.open(path)
        img.thumbnail((max_size, max_size), Image.LANCZOS)
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


THEMES = {
    "clair": {
        "bg": "#f5f6fa", "fg": "#2d3436", "card": "#ffffff", "card_fg": "#2d3436",
        "header_bg": "#6c5ce7", "header_fg": "#ffffff",
        "tree_bg": "#ffffff", "tree_fg": "#2d3436", "tree_alt": "#f0f1f7",
        "select_bg": "#6c5ce7", "select_fg": "#ffffff",
        "entry_bg": "#ffffff", "entry_fg": "#2d3436",
        "border": "#dfe6e9", "accent": "#6c5ce7", "accent_hover": "#5a4bd1",
        "btn_bg": "#6c5ce7", "btn_fg": "#ffffff",
        "btn_secondary_bg": "#dfe6e9", "btn_secondary_fg": "#2d3436",
        "danger": "#e17055", "warning": "#fdcb6e", "success": "#00b894",
        "duplicate": "#ffeaa7", "status_bg": "#dfe6e9", "status_fg": "#2d3436",
        "preview_bg": "#ffffff", "muted": "#636e72",
    },
    "sombre": {
        "bg": "#0f0f1a", "fg": "#e0e0f0", "card": "#1a1a2e", "card_fg": "#e0e0f0",
        "header_bg": "#6c5ce7", "header_fg": "#ffffff",
        "tree_bg": "#16162a", "tree_fg": "#e0e0f0", "tree_alt": "#1e1e38",
        "select_bg": "#a29bfe", "select_fg": "#0f0f1a",
        "entry_bg": "#252540", "entry_fg": "#e0e0f0",
        "border": "#2d2d4a", "accent": "#a29bfe", "accent_hover": "#8b7ff5",
        "btn_bg": "#6c5ce7", "btn_fg": "#ffffff",
        "btn_secondary_bg": "#2d2d4a", "btn_secondary_fg": "#e0e0f0",
        "danger": "#ff7675", "warning": "#ffeaa7", "success": "#55efc4",
        "duplicate": "#3d3d1a", "status_bg": "#1a1a2e", "status_fg": "#a0a0c0",
        "preview_bg": "#16162a", "muted": "#7070a0",
    },
}


class PrintFolderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.history = load_history()
        self.title("PrintFolder")
        self.geometry(self.cfg.get("window_geometry", "1100x700"))
        self.minsize(900, 550)

        self.root_dir = None
        self.selected = set()
        self.rows = {}
        self.duplicates = {}
        self.dup_paths = set()
        self.print_queue = queue.Queue()
        self.print_thread = None
        self.cancel_print = False
        self._preview_photo = None

        self._build_menu()
        self._build_ui()
        self.apply_theme(self.cfg.get("theme", "clair"))
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_menu(self):
        menubar = tk.Menu(self)
        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="📂 Ouvrir un dossier...", command=self.choose_dir)
        m_file.add_separator()
        m_file.add_command(label="🚪 Quitter", command=self.on_close)
        menubar.add_cascade(label="Fichier", menu=m_file)
        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label="☀️ Thème clair", command=lambda: self.set_theme("clair"))
        m_view.add_command(label="🌙 Thème sombre", command=lambda: self.set_theme("sombre"))
        menubar.add_cascade(label="Affichage", menu=m_view)
        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="🔍 Détecter les doublons", command=self.detect_duplicates)
        m_tools.add_command(label="📜 Historique des impressions", command=self.show_history)
        menubar.add_cascade(label="Outils", menu=m_tools)
        self.config(menu=menubar)

    def _build_ui(self):
        t = THEMES[self.cfg.get("theme", "clair")]

        self.header = tk.Frame(self, bg=t["header_bg"], height=56)
        self.header.pack(fill=tk.X)
        self.header.pack_propagate(False)
        title_lbl = tk.Label(self.header, text="🖨️ PrintFolder", bg=t["header_bg"],
                             fg=t["header_fg"], font=("Segoe UI", 16, "bold"))
        title_lbl.pack(side=tk.LEFT, padx=16, pady=10)
        theme_btn = tk.Label(self.header, text="🌙" if self.cfg.get("theme") == "clair" else "☀️",
                             bg=t["header_bg"], fg=t["header_fg"], font=("Segoe UI", 14), cursor="hand2")
        theme_btn.pack(side=tk.RIGHT, padx=16)
        theme_btn.bind("<Button-1>", lambda _e: self.set_theme(
            "sombre" if self.cfg.get("theme") == "clair" else "clair"))

        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, padx=12, pady=(8, 4))

        ttk.Label(toolbar, text="📁 Dossier :").pack(side=tk.LEFT)
        self.path_var = tk.StringVar()
        self.path_entry = ttk.Entry(toolbar, textvariable=self.path_var, width=55, font=("Segoe UI", 10))
        self.path_entry.pack(side=tk.LEFT, padx=(4, 4))
        self.path_entry.bind("<Return>", lambda _e: self.reload())

        recent = self.cfg.get("recent_dirs", [])
        if recent:
            self.recent_combo = ttk.Combobox(toolbar, values=recent[:5], state="readonly", width=30,
                                             font=("Segoe UI", 9))
            self.recent_combo.set("Récents...")
            self.recent_combo.pack(side=tk.LEFT, padx=4)
            self.recent_combo.bind("<<ComboboxSelected>>", self._on_recent)

        ttk.Button(toolbar, text="Parcourir", command=self.choose_dir).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="↻ Charger", command=self.reload).pack(side=tk.LEFT, padx=2)

        actions = ttk.Frame(self)
        actions.pack(fill=tk.X, padx=12, pady=(0, 4))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(actions, text="🔎").pack(side=tk.LEFT)
        ttk.Entry(actions, textvariable=self.search_var, width=20, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(actions, text="Tri :").pack(side=tk.LEFT)
        self.sort_var = tk.StringVar(value=self.cfg.get("sort", "nom"))
        self.sort_var.trace_add("write", lambda *_: self.reload())
        ttk.Combobox(actions, textvariable=self.sort_var, values=["nom", "taille", "date"],
                     state="readonly", width=8).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Button(actions, text="☑ Tout cocher", command=self.check_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(actions, text="☐ Tout décocher", command=self.uncheck_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(actions, text="🔍 Doublons", command=self.detect_duplicates).pack(side=tk.LEFT, padx=2)

        self.print_btn = ttk.Button(actions, text="🖨️ Imprimer la sélection", command=self.start_print)
        self.print_btn.pack(side=tk.RIGHT, padx=2)

        filters = ttk.LabelFrame(self, text="  Filtres avancés  ", padding=6)
        filters.pack(fill=tk.X, padx=12, pady=(0, 6))
        self.ext_var = tk.StringVar()
        self.ext_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Extensions :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.ext_var, width=14, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 10))
        self.minsize_var = tk.StringVar()
        self.minsize_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Taille min (Ko) :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.minsize_var, width=7, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 10))
        self.maxsize_var = tk.StringVar()
        self.maxsize_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Taille max (Ko) :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.maxsize_var, width=7, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 10))
        self.date_var = tk.StringVar()
        self.date_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Modifié après :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.date_var, width=12, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 0))
        ttk.Label(filters, text="(AAAA-MM-JJ)", font=("Segoe UI", 8, "italic")).pack(side=tk.LEFT, padx=(2, 0))

        body = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))

        tree_container = ttk.Frame(body)
        body.add(tree_container, weight=3)
        self.tree = ttk.Treeview(tree_container, columns=("check", "name", "size", "path"),
                                 show="headings", selectmode="extended")
        self.tree.heading("check", text="")
        self.tree.heading("name", text="  Nom")
        self.tree.heading("size", text="Taille")
        self.tree.heading("path", text="Chemin relatif")
        self.tree.column("check", width=36, anchor=tk.CENTER)
        self.tree.column("name", width=240)
        self.tree.column("size", width=90, anchor=tk.E)
        self.tree.column("path", width=300)
        vsb = ttk.Scrollbar(tree_container, orient=tk.VERTICAL, command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_container, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_container.grid_rowconfigure(0, weight=1)
        tree_container.grid_columnconfigure(0, weight=1)
        self.tree.bind("<ButtonRelease-1>", self.on_click)
        self.tree.bind("<space>", lambda _e: self.toggle_selected_rows())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_preview())

        preview_container = ttk.LabelFrame(body, text="  Aperçu  ", padding=8)
        body.add(preview_container, weight=1)
        self.preview_img_label = tk.Label(preview_container, text="🖼️", font=("Segoe UI", 40))
        self.preview_img_label.pack(pady=(4, 2))
        self.preview_name = tk.Label(preview_container, text="Aucun fichier sélectionné",
                                     font=("Segoe UI", 10, "bold"), wraplength=220)
        self.preview_name.pack()
        self.preview_info = tk.Text(preview_container, wrap=tk.WORD, width=32, height=12,
                                    state=tk.DISABLED, relief="flat", font=("Segoe UI", 9))
        self.preview_info.pack(fill=tk.BOTH, expand=True, pady=4)

        status_frame = tk.Frame(self, height=30)
        status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        status_frame.pack_propagate(False)
        self.progress = ttk.Progressbar(status_frame, mode="determinate")
        self.progress.pack(fill=tk.X, padx=12, pady=(4, 0))
        self.progress.pack_forget()
        self.status_var = tk.StringVar(value="Prêt — aucun dossier chargé.")
        self.status_lbl = tk.Label(status_frame, textvariable=self.status_var,
                                   anchor=tk.W, font=("Segoe UI", 9), padx=12)
        self.status_lbl.pack(fill=tk.X, pady=(2, 4))

    def apply_theme(self, theme_name):
        self.cfg["theme"] = theme_name
        t = THEMES.get(theme_name, THEMES["clair"])
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.configure(bg=t["bg"])
        style.configure(".", background=t["bg"], foreground=t["fg"],
                        fieldbackground=t["entry_bg"], bordercolor=t["border"])
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabel", background=t["bg"], foreground=t["fg"])
        style.configure("TLabelframe", background=t["bg"], foreground=t["fg"], bordercolor=t["border"])
        style.configure("TLabelframe.Label", background=t["bg"], foreground=t["muted"])
        style.configure("TButton", background=t["btn_secondary_bg"], foreground=t["btn_secondary_fg"],
                        font=("Segoe UI", 10), padding=(10, 4))
        style.map("TButton", background=[("active", t["border"])], foreground=[("active", t["fg"])])
        style.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"],
                        insertcolor=t["fg"], bordercolor=t["border"])
        style.configure("TCombobox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"],
                        background=t["entry_bg"])
        style.configure("Treeview", background=t["tree_bg"], foreground=t["tree_fg"],
                        fieldbackground=t["tree_bg"], font=("Segoe UI", 10), rowheight=24)
        style.configure("Treeview.Heading", background=t["card"], foreground=t["fg"],
                        font=("Segoe UI", 10, "bold"), padding=(6, 4))
        style.map("Treeview", background=[("selected", t["select_bg"])],
                  foreground=[("selected", t["select_fg"])])
        style.map("Treeview.Heading", background=[("active", t["border"])])
        style.configure("Horizontal.TProgressbar", background=t["accent"], troughcolor=t["border"])
        style.configure("Vertical.TScrollbar", background=t["card"], troughcolor=t["bg"])
        style.configure("Horizontal.TScrollbar", background=t["card"], troughcolor=t["bg"])
        style.configure("TPanedwindow", background=t["bg"])

        for widget in self.winfo_children():
            self._color_widget(widget, t)

        self.tree.tag_configure("dup", background=t["duplicate"], foreground=t["fg"])
        self.preview_info.configure(bg=t["preview_bg"], fg=t["card_fg"], insertbackground=t["fg"])
        if hasattr(self, "status_lbl"):
            self.status_lbl.configure(bg=t["status_bg"], fg=t["status_fg"])
        if hasattr(self, "header"):
            self.header.configure(bg=t["header_bg"])
            for w in self.header.winfo_children():
                w.configure(bg=t["header_bg"], fg=t["header_fg"])
        if hasattr(self, "preview_img_label"):
            self.preview_img_label.configure(bg=t["bg"], fg=t["muted"])
        if hasattr(self, "preview_name"):
            self.preview_name.configure(bg=t["bg"], fg=t["fg"])

        for frame in self.winfo_children():
            if isinstance(frame, tk.Frame) and frame is not self.header:
                frame.configure(bg=t["status_bg"])

    def _color_widget(self, widget, t):
        try:
            if isinstance(widget, tk.Frame):
                widget.configure(bg=t["bg"])
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            self._color_widget(child, t)

    def set_theme(self, name):
        self.apply_theme(name)
        save_config(self.cfg)
        theme_btn = None
        for w in self.header.winfo_children():
            if w.cget("text") in ("🌙", "☀️"):
                theme_btn = w
        if theme_btn:
            theme_btn.configure(text="🌙" if name == "clair" else "☀️")

    def _on_recent(self, _e):
        val = self.recent_combo.get()
        if val and val != "Récents..." and os.path.isdir(val):
            self.path_var.set(val)
            self.reload()

    def choose_dir(self):
        d = filedialog.askdirectory()
        if d:
            self.path_var.set(d)
            self.reload()

    def add_recent_dir(self, path):
        recent = self.cfg.setdefault("recent_dirs", [])
        if path in recent:
            recent.remove(path)
        recent.insert(0, path)
        del recent[10:]
        save_config(self.cfg)

    def detect_duplicates(self):
        if not self.root_dir:
            messagebox.showinfo("PrintFolder", "Chargez d'abord un dossier.")
            return
        files = gather_entries(self.root_dir)
        self.status_var.set("🔍 Calcul des doublons (MD5)...")
        self.update_idletasks()
        self.duplicates = find_duplicates(files)
        self.dup_paths = {p for paths in self.duplicates.values() for p in paths}
        n = len(self.dup_paths)
        self.status_var.set(f"⚠️ {n} fichier(s) en double détecté(s).")
        self.reload()
        if self.duplicates:
            msg = f"{len(self.duplicates)} groupe(s) de doublons ({n} fichiers) :\n\n"
            for h, paths in list(self.duplicates.items())[:10]:
                msg += f"• {os.path.basename(paths[0])} ×{len(paths)}\n"
                for p in paths:
                    msg += f"    📄 {os.path.relpath(p, self.root_dir)}\n"
            if len(self.duplicates) > 10:
                msg += f"... et {len(self.duplicates) - 10} autre(s) groupe(s)"
            messagebox.showinfo("🔍 Doublons détectés", msg)

    def _passes_filters(self, path):
        ext = self.ext_var.get().strip().lower()
        if ext:
            exts = [e.strip() for e in ext.split(",") if e.strip()]
            exts = [e if e.startswith(".") else "." + e for e in exts]
            if os.path.splitext(path)[1].lower() not in exts:
                return False
        try:
            minsize = float(self.minsize_var.get().strip() or 0) * 1024
        except ValueError:
            minsize = 0
        try:
            maxsize = float(self.maxsize_var.get().strip() or 0) * 1024
        except ValueError:
            maxsize = 0
        size, mtime = file_info(path)
        if minsize > 0 and size < minsize:
            return False
        if maxsize > 0 and size > maxsize:
            return False
        date_str = self.date_var.get().strip()
        if date_str:
            try:
                limit = datetime.strptime(date_str, "%Y-%m-%d").timestamp()
                if mtime < limit:
                    return False
            except ValueError:
                pass
        return True

    def reload(self):
        root = self.path_var.get().strip().strip('"')
        if not root or not os.path.isdir(root):
            return
        self.root_dir = os.path.abspath(root)
        self.add_recent_dir(self.root_dir)
        self.selected &= set(gather_entries(self.root_dir))
        files = sort_files(gather_entries(self.root_dir), self.sort_var.get())
        keyword = self.search_var.get().strip().lower()

        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        parent_iid = {}
        for dirpath, dirnames, filenames in os.walk(self.root_dir):
            dirnames.sort()
            rel_dir = os.path.relpath(dirpath, self.root_dir)
            pid = parent_iid.get(rel_dir, "")
            if dirpath != self.root_dir:
                dir_depth = rel_dir.count(os.sep)
                dir_indent = "    " * dir_depth
                dir_display = dir_indent + "📁 " + os.path.basename(dirpath) + "/"
                iid = self.tree.insert(pid, tk.END, text=dir_display,
                                       values=(self.dir_mark(dirpath), dir_display, "", rel_dir))
                self.rows[iid] = (dirpath, True)
                parent_iid[rel_dir] = iid
            depth = rel_dir.count(os.sep) + (1 if rel_dir != "." else 0)
            indent = "    " * depth
            for f in files:
                if os.path.dirname(f) != dirpath:
                    continue
                if keyword and keyword not in os.path.basename(f).lower():
                    continue
                if not self._passes_filters(f):
                    continue
                size, _ = file_info(f)
                mark = CHECKED if f in self.selected else UNCHECKED
                tag = "dup" if f in self.dup_paths else ""
                icon = self._file_icon(f)
                display = indent + icon + os.path.basename(f)
                iid = self.tree.insert(pid, tk.END, text=display,
                                       values=(mark, display, self._fmt_size(size),
                                               os.path.relpath(f, self.root_dir)),
                                       tags=(tag,) if tag else ())
                self.rows[iid] = (f, False)
        self.update_status()

    def _file_icon(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext in IMAGE_EXTS:
            return "🖼️ "
        if ext in PDF_EXTS:
            return "📕 "
        if ext in TEXT_EXTS:
            return "📄 "
        if ext in (".zip", ".tar", ".gz", ".rar", ".7z"):
            return "📦 "
        if ext in (".mp3", ".wav", ".flac", ".ogg"):
            return "🎵 "
        if ext in (".mp4", ".mkv", ".avi", ".mov"):
            return "🎬 "
        if ext in (".exe", ".msi", ".bat", ".sh"):
            return "⚙️ "
        return "📄 "

    def _fmt_size(self, size):
        if size < 1024:
            return f"{size} o"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} Ko"
        return f"{size / (1024 * 1024):.1f} Mo"

    def dir_mark(self, dirpath):
        sub = [f for f in gather_entries(self.root_dir)
               if os.path.abspath(f).startswith(os.path.abspath(dirpath) + os.sep)]
        return CHECKED if sub and all(f in self.selected for f in sub) else UNCHECKED

    def files_under(self, dirpath):
        return [f for f in gather_entries(self.root_dir)
                if os.path.abspath(f).startswith(os.path.abspath(dirpath) + os.sep)]

    def on_click(self, event):
        iid = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        if iid and col == "#1":
            self.toggle(iid)

    def toggle_selected_rows(self):
        for iid in self.tree.selection():
            self.toggle(iid)

    def toggle(self, iid):
        path, is_dir = self.rows[iid]
        if is_dir:
            sub = self.files_under(path)
            if sub and all(f in self.selected for f in sub):
                self.selected.difference_update(sub)
            else:
                self.selected.update(sub)
        elif path in self.selected:
            self.selected.discard(path)
        else:
            self.selected.add(path)
        self.refresh_marks()

    def refresh_marks(self):
        for iid, (path, is_dir) in self.rows.items():
            if is_dir:
                self.tree.set(iid, "check", self.dir_mark(path))
            else:
                self.tree.set(iid, "check", CHECKED if path in self.selected else UNCHECKED)
        self.update_status()

    def check_all(self):
        if self.root_dir:
            self.selected = set(gather_entries(self.root_dir))
            self.refresh_marks()

    def uncheck_all(self):
        self.selected.clear()
        self.refresh_marks()

    def update_status(self):
        n = len(self.selected)
        total = sum(file_info(f)[0] for f in self.selected)
        self.status_var.set(f"☑ {n} fichier(s) coché(s) — {self._fmt_size(total)} au total")

    def show_preview(self):
        sel = self.tree.selection()
        self.preview_info.configure(state=tk.NORMAL)
        self.preview_info.delete("1.0", tk.END)
        self._preview_photo = None
        if not sel or sel[0] not in self.rows:
            self.preview_img_label.configure(image="", text="🖼️")
            self.preview_name.configure(text="Aucun fichier sélectionné")
            self.preview_info.insert(tk.END, "Sélectionnez un fichier dans la liste pour voir son aperçu.")
            self.preview_info.configure(state=tk.DISABLED)
            return
        path, is_dir = self.rows[sel[0]]
        t = THEMES[self.cfg["theme"]]
        if is_dir:
            sub = self.files_under(path)
            self.preview_img_label.configure(image="", text="📁")
            self.preview_name.configure(text=os.path.basename(path) + "/")
            total = sum(file_info(f)[0] for f in sub)
            self.preview_info.insert(tk.END, f"📁 Dossier\n\n{len(sub)} fichier(s)\nTaille totale : {self._fmt_size(total)}")
        else:
            size, mtime = file_info(path)
            ext = os.path.splitext(path)[1].lower()
            icon = self._file_icon(path).strip()
            self.preview_name.configure(text=os.path.basename(path))
            info = f"{icon} {ext or 'fichier'}\n"
            info += f"Taille : {self._fmt_size(size)}\n"
            info += f"Modifié : {datetime.fromtimestamp(mtime).strftime('%d/%m/%Y %H:%M')}\n"
            if path in self.dup_paths:
                info += f"\n⚠️ DOUBLON détecté\n"
            if ext in IMAGE_EXTS and HAS_PIL:
                photo = make_thumbnail(path)
                if photo:
                    self._preview_photo = photo
                    self.preview_img_label.configure(image=photo, text="")
                    try:
                        with Image.open(path) as img:
                            info += f"Dimensions : {img.width}×{img.height}px\n"
                            info += f"Format : {img.format or '?'}\n"
                    except Exception:
                        pass
                else:
                    self.preview_img_label.configure(image="", text="🖼️")
                    info += "\n(Aperçu image indisponible)\n"
            elif ext in IMAGE_EXTS:
                self.preview_img_label.configure(image="", text="🖼️")
                info += "\n(Pillow non installé — aperçu image indisponible)\n"
            else:
                self.preview_img_label.configure(image="", text=icon if icon else "📄")
            if ext in TEXT_EXTS:
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        content = f.read(1500)
                    info += f"\n─── Extrait ───\n{content}"
                except OSError:
                    pass
            elif ext in PDF_EXTS:
                info += f"\n📕 Document PDF ({self._fmt_size(size)})"
            self.preview_info.insert(tk.END, info)
        self.preview_info.configure(state=tk.DISABLED)

    def start_print(self):
        if not self.selected:
            messagebox.showinfo("PrintFolder", "Aucun fichier coché.")
            return
        n = len(self.selected)
        total = sum(file_info(f)[0] for f in self.selected)
        if not messagebox.askyesno("Confirmation",
                                   f"🖨️ Imprimer {n} fichier(s) ({self._fmt_size(total)}) ?"):
            return
        self.cancel_print = False
        for f in sorted(self.selected):
            self.print_queue.put(f)
        self.progress.configure(maximum=n, value=0)
        self.progress.pack(fill=tk.X, padx=12, pady=(4, 0))
        self.print_thread = threading.Thread(target=self._print_worker, daemon=True)
        self.print_thread.start()
        self._poll_print()

    def _print_worker(self):
        ok, ko = 0, []
        while not self.cancel_print:
            try:
                f = self.print_queue.get_nowait()
            except queue.Empty:
                break
            success, err = send_to_printer(f)
            if success:
                ok += 1
            else:
                ko.append((os.path.relpath(f, self.root_dir) if self.root_dir else f, err))
            self.print_queue.task_done()
        self._print_result = (ok, ko)

    def _poll_print(self):
        if self.print_thread and self.print_thread.is_alive():
            done = int(self.progress.cget("maximum")) - self.print_queue.qsize()
            self.progress.configure(value=done)
            n = int(self.progress.cget("maximum"))
            self.status_var.set(f"🖨️ Impression en cours... {done}/{n} fichier(s)")
            self.after(200, self._poll_print)
        else:
            done = int(self.progress.cget("maximum")) - self.print_queue.qsize()
            self.progress.configure(value=done)
            ok, ko = getattr(self, "_print_result", (0, []))
            self.progress.pack_forget()
            self._record_history(ok, ko)
            self.update_status()
            icon = "✅" if not ko else "⚠️"
            msg = f"{icon} Imprimés avec succès : {ok}\nÉchecs : {len(ko)}"
            for rel, err in ko:
                msg += f"\n  ❌ {rel} : {err}"
            messagebox.showinfo("Récapitulatif", msg)

    def _record_history(self, ok, ko):
        entry = {
            "date": datetime.now().isoformat(timespec="seconds"),
            "dossier": self.root_dir,
            "nb_fichiers": len(self.selected),
            "succes": ok,
            "echecs": len(ko),
        }
        impressions = self.history.setdefault("impressions", [])
        impressions.insert(0, entry)
        del impressions[50:]
        save_history(self.history)

    def show_history(self):
        win = tk.Toplevel(self)
        win.title("📜 Historique des impressions")
        win.geometry("650x450")
        t = THEMES[self.cfg["theme"]]
        win.configure(bg=t["bg"])
        txt = tk.Text(win, wrap=tk.WORD, padx=12, pady=12, font=("Segoe UI", 10),
                      bg=t["preview_bg"], fg=t["card_fg"])
        txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        impressions = self.history.get("impressions", [])
        if not impressions:
            txt.insert(tk.END, "Aucune impression enregistrée pour le moment.")
        else:
            for e in impressions:
                icon = "✅" if e["echecs"] == 0 else "⚠️"
                txt.insert(tk.END,
                           f"{icon} {e['date']}  —  {os.path.basename(e.get('dossier') or '?')}\n"
                           f"   {e['nb_fichiers']} fichier(s) · {e['succes']} OK · {e['echecs']} échec(s)\n\n")
        txt.configure(state=tk.DISABLED)

    def on_close(self):
        self.cfg["sort"] = self.sort_var.get()
        self.cfg["window_geometry"] = self.geometry()
        save_config(self.cfg)
        self.destroy()


if __name__ == "__main__":
    PrintFolderApp().mainloop()
