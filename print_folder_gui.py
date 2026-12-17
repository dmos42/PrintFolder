#!/usr/bin/env python3
"""PrintFolder - interface graphique moderne pour imprimer les fichiers d'un dossier."""

import hashlib
import json
import os
import platform
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from print_selector import (PRINT_PROFILES, export_to_pdf, file_info,
                            gather_entries, list_printers, send_to_printer, sort_files)

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False

UNCHECKED = "☐"
CHECKED = "☑"

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "printfolder")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
HISTORY_FILE = os.path.join(CONFIG_DIR, "history.json")
QUEUE_FILE = os.path.join(CONFIG_DIR, "queue.json")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".ico"}
TEXT_EXTS = {".txt", ".md", ".py", ".json", ".csv", ".xml", ".html", ".css", ".js",
             ".log", ".yml", ".yaml", ".ini", ".cfg", ".sh", ".bat", ".c", ".cpp", ".h"}
PDF_EXTS = {".pdf"}


def load_config():
    defaults = {
        "theme": "clair", "sort": "nom", "recent_dirs": [],
        "window_geometry": "1150x720", "printer": "", "profile": "Standard",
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


def load_queue():
    try:
        with open(QUEUE_FILE, encoding="utf-8") as f:
            data = json.load(f)
            return data.get("pending", [])
    except (OSError, json.JSONDecodeError):
        return []


def save_queue(pending):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump({"pending": pending}, f, indent=2, ensure_ascii=False)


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
    if not HAS_PIL:
        return None
    try:
        img = Image.open(path)
        img.thumbnail((max_size, max_size), Image.LANCZOS)
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


def make_pdf_thumbnail(path, max_size=180):
    if not HAS_FITZ:
        return None
    try:
        doc = fitz.open(path)
        if doc.page_count < 1:
            return None
        page = doc[0]
        pix = page.get_pixmap(matrix=fitz.Matrix(max_size / page.rect.width, max_size / page.rect.height))
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


THEMES = {
    "clair": {
        "bg": "#f5f6fa", "fg": "#2d3436", "card": "#ffffff", "card_fg": "#2d3436",
        "header_bg": "#6c5ce7", "header_fg": "#ffffff",
        "tree_bg": "#ffffff", "tree_fg": "#2d3436",
        "select_bg": "#6c5ce7", "select_fg": "#ffffff",
        "entry_bg": "#ffffff", "entry_fg": "#2d3436",
        "border": "#dfe6e9", "accent": "#6c5ce7",
        "btn_secondary_bg": "#dfe6e9", "btn_secondary_fg": "#2d3436",
        "duplicate": "#ffeaa7", "status_bg": "#dfe6e9", "status_fg": "#2d3436",
        "preview_bg": "#ffffff", "muted": "#636e72",
    },
    "sombre": {
        "bg": "#0f0f1a", "fg": "#e0e0f0", "card": "#1a1a2e", "card_fg": "#e0e0f0",
        "header_bg": "#6c5ce7", "header_fg": "#ffffff",
        "tree_bg": "#16162a", "tree_fg": "#e0e0f0",
        "select_bg": "#a29bfe", "select_fg": "#0f0f1a",
        "entry_bg": "#252540", "entry_fg": "#e0e0f0",
        "border": "#2d2d4a", "accent": "#a29bfe",
        "btn_secondary_bg": "#2d2d4a", "btn_secondary_fg": "#e0e0f0",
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
        self.geometry(self.cfg.get("window_geometry", "1150x720"))
        self.minsize(950, 580)

        self.root_dir = None
        self.selected = set()
        self.rows = {}
        self.duplicates = {}
        self.dup_paths = set()
        self._files_cache = []
        self._entries_cache = {}
        self.print_queue = queue.Queue()
        self.print_thread = None
        self.cancel_print = False
        self._preview_photo = None
        self._loading = False
        self._load_id = 0

        self.printers = list_printers()

        self._build_menu()
        self._build_ui()
        self.apply_theme(self.cfg.get("theme", "clair"))
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        pending = load_queue()
        if pending:
            self.after(500, lambda: self._resume_queue(pending))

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
        m_tools.add_command(label="📜 Historique", command=self.show_history)
        menubar.add_cascade(label="Outils", menu=m_tools)
        self.config(menu=menubar)

    def _build_ui(self):
        t = THEMES[self.cfg.get("theme", "clair")]

        self.header = tk.Frame(self, bg=t["header_bg"], height=56)
        self.header.pack(fill=tk.X)
        self.header.pack_propagate(False)
        tk.Label(self.header, text="🖨️ PrintFolder", bg=t["header_bg"],
                 fg=t["header_fg"], font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT, padx=16, pady=10)
        theme_btn = tk.Label(self.header, text="🌙" if self.cfg.get("theme") == "clair" else "☀️",
                             bg=t["header_bg"], fg=t["header_fg"], font=("Segoe UI", 14), cursor="hand2")
        theme_btn.pack(side=tk.RIGHT, padx=16)
        theme_btn.bind("<Button-1>", lambda _e: self.set_theme(
            "sombre" if self.cfg.get("theme") == "clair" else "clair"))

        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, padx=12, pady=(8, 4))
        ttk.Label(toolbar, text="📁 Dossier :").pack(side=tk.LEFT)
        self.path_var = tk.StringVar()
        self.path_entry = ttk.Entry(toolbar, textvariable=self.path_var, width=50, font=("Segoe UI", 10))
        self.path_entry.pack(side=tk.LEFT, padx=(4, 4))
        self.path_entry.bind("<Return>", lambda _e: self.reload())
        recent = self.cfg.get("recent_dirs", [])
        if recent:
            self.recent_combo = ttk.Combobox(toolbar, values=recent[:5], state="readonly", width=28,
                                             font=("Segoe UI", 9))
            self.recent_combo.set("Récents...")
            self.recent_combo.pack(side=tk.LEFT, padx=4)
            self.recent_combo.bind("<<ComboboxSelected>>", self._on_recent)
        ttk.Button(toolbar, text="Parcourir", command=self.choose_dir).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="↻", command=self.reload).pack(side=tk.LEFT, padx=2)

        print_bar = ttk.Frame(self)
        print_bar.pack(fill=tk.X, padx=12, pady=(0, 4))
        ttk.Label(print_bar, text="🖨️ Imprimante :").pack(side=tk.LEFT)
        self.printer_var = tk.StringVar(value=self.cfg.get("printer") or self.printers[0])
        self.printer_combo = ttk.Combobox(print_bar, textvariable=self.printer_var, values=self.printers,
                                          state="readonly", width=28, font=("Segoe UI", 10))
        self.printer_combo.pack(side=tk.LEFT, padx=(4, 10))
        self.printer_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_printer())

        ttk.Label(print_bar, text="⚙️ Profil :").pack(side=tk.LEFT)
        self.profile_var = tk.StringVar(value=self.cfg.get("profile", "Standard"))
        self.profile_combo = ttk.Combobox(print_bar, textvariable=self.profile_var,
                                          values=list(PRINT_PROFILES.keys()), state="readonly", width=18,
                                          font=("Segoe UI", 10))
        self.profile_combo.pack(side=tk.LEFT, padx=(4, 10))
        self.profile_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_profile())

        actions = ttk.Frame(self)
        actions.pack(fill=tk.X, padx=12, pady=(0, 4))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(actions, text="🔎").pack(side=tk.LEFT)
        ttk.Entry(actions, textvariable=self.search_var, width=18, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(actions, text="Tri :").pack(side=tk.LEFT)
        self.sort_var = tk.StringVar(value=self.cfg.get("sort", "nom"))
        self.sort_var.trace_add("write", lambda *_: self.reload())
        ttk.Combobox(actions, textvariable=self.sort_var, values=["nom", "taille", "date"],
                     state="readonly", width=8).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Button(actions, text="☑ Tout", command=self.check_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(actions, text="☐ Rien", command=self.uncheck_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(actions, text="🔍 Doublons", command=self.detect_duplicates).pack(side=tk.LEFT, padx=2)
        ttk.Button(actions, text="📄 Vers PDF", command=self.start_pdf_export).pack(side=tk.RIGHT, padx=2)
        self.print_btn = ttk.Button(actions, text="🖨️ Imprimer", command=self.start_print)
        self.print_btn.pack(side=tk.RIGHT, padx=2)

        filters = ttk.LabelFrame(self, text="  Filtres  ", padding=6)
        filters.pack(fill=tk.X, padx=12, pady=(0, 6))
        self.ext_var = tk.StringVar()
        self.ext_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Ext :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.ext_var, width=12, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 8))
        self.minsize_var = tk.StringVar()
        self.minsize_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Min (Ko) :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.minsize_var, width=6, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 8))
        self.maxsize_var = tk.StringVar()
        self.maxsize_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Max (Ko) :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.maxsize_var, width=6, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 8))
        self.date_var = tk.StringVar()
        self.date_var.trace_add("write", lambda *_: self.reload())
        ttk.Label(filters, text="Modifié après :").pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.date_var, width=11, font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=(2, 0))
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
        self.tree.heading("path", text="Chemin")
        self.tree.column("check", width=36, anchor=tk.CENTER)
        self.tree.column("name", width=260)
        self.tree.column("size", width=80, anchor=tk.E)
        self.tree.column("path", width=280)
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

        preview_container = ttk.LabelFrame(body, text="  Aperçu du rendu  ", padding=8)
        body.add(preview_container, weight=1)
        self.preview_img_label = tk.Label(preview_container, text="🖼️", font=("Segoe UI", 40))
        self.preview_img_label.pack(pady=(4, 2))
        self.preview_name = tk.Label(preview_container, text="Aucun fichier sélectionné",
                                     font=("Segoe UI", 10, "bold"), wraplength=220)
        self.preview_name.pack()
        self.preview_info = tk.Text(preview_container, wrap=tk.WORD, width=32, height=12,
                                    state=tk.DISABLED, relief="flat", font=("Segoe UI", 9))
        self.preview_info.pack(fill=tk.BOTH, expand=True, pady=4)

        status_frame = tk.Frame(self, height=32)
        status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        status_frame.pack_propagate(False)
        self.progress = ttk.Progressbar(status_frame, mode="determinate")
        self.progress.pack(fill=tk.X, padx=12, pady=(4, 0))
        self.progress.pack_forget()
        self.status_var = tk.StringVar(value="Prêt.")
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
        style.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], insertcolor=t["fg"])
        style.configure("TCombobox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"])
        style.configure("Treeview", background=t["tree_bg"], foreground=t["tree_fg"],
                        fieldbackground=t["tree_bg"], font=("Segoe UI", 10), rowheight=24)
        style.configure("Treeview.Heading", background=t["card"], foreground=t["fg"],
                        font=("Segoe UI", 10, "bold"), padding=(6, 4))
        style.map("Treeview", background=[("selected", t["select_bg"])],
                  foreground=[("selected", t["select_fg"])])
        style.configure("Horizontal.TProgressbar", background=t["accent"], troughcolor=t["border"])
        style.configure("TPanedwindow", background=t["bg"])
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

    def set_theme(self, name):
        self.apply_theme(name)
        save_config(self.cfg)
        for w in self.header.winfo_children():
            if w.cget("text") in ("🌙", "☀️"):
                w.configure(text="🌙" if name == "clair" else "☀️")

    def _save_printer(self):
        self.cfg["printer"] = self.printer_var.get()
        save_config(self.cfg)

    def _save_profile(self):
        self.cfg["profile"] = self.profile_var.get()
        save_config(self.cfg)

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
        files = list(self._files_cache or gather_entries(self.root_dir))
        self.status_var.set("🔍 Calcul des doublons (MD5)...")
        self.update_idletasks()

        def work():
            dups = find_duplicates(files)
            self.after(0, lambda: self._finish_duplicates(dups))

        threading.Thread(target=work, daemon=True).start()

    def _finish_duplicates(self, dups):
        self.duplicates = dups
        self.dup_paths = {p for paths in dups.values() for p in paths}
        n = len(self.dup_paths)
        self.status_var.set(f"⚠️ {n} fichier(s) en double.")
        self.reload()
        if dups:
            msg = f"{len(dups)} groupe(s) de doublons ({n} fichiers) :\n\n"
            for h, paths in list(dups.items())[:10]:
                msg += f"• {os.path.basename(paths[0])} ×{len(paths)}\n"
                for p in paths:
                    msg += f"    📄 {os.path.relpath(p, self.root_dir)}\n"
            if len(dups) > 10:
                msg += f"... et {len(dups) - 10} autre(s) groupe(s)"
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
        """Lance le chargement de l'arborescence dans un thread pour ne pas bloquer l'UI."""
        root = self.path_var.get().strip().strip('"')
        if not root or not os.path.isdir(root):
            return
        self._load_id += 1
        load_id = self._load_id
        self._loading = True
        self.status_var.set("⏳ Chargement...")
        self.tree.delete(*self.tree.get_children())

        def work():
            files = sort_files(gather_entries(root), self.sort_var.get())
            entries_data = []
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames.sort()
                rel_dir = os.path.relpath(dirpath, root)
                depth = rel_dir.count(os.sep) + (1 if rel_dir != "." else 0)
                entries_data.append((dirpath, rel_dir, depth, True, None))
                for f in files:
                    if os.path.dirname(f) == dirpath:
                        entries_data.append((f, os.path.relpath(f, root), depth, False, f))
            self.after(0, lambda: self._populate_tree(root, files, entries_data, load_id))

        threading.Thread(target=work, daemon=True).start()

    def _populate_tree(self, root, files, entries_data, load_id):
        if load_id != self._load_id:
            return
        self._loading = False
        self.root_dir = os.path.abspath(root)
        self._files_cache = files
        self.add_recent_dir(self.root_dir)
        self.selected &= set(files)
        keyword = self.search_var.get().strip().lower()

        self.rows = {}
        parent_iid = {}
        for path, rel, depth, is_dir, fpath in entries_data:
            pid = parent_iid.get(os.path.dirname(rel), "")
            if is_dir:
                if path == self.root_dir:
                    continue
                dir_indent = "    " * (rel.count(os.sep))
                display = dir_indent + "📁 " + os.path.basename(path) + "/"
                iid = self.tree.insert(pid, tk.END, text=display,
                                       values=(self.dir_mark(path), display, "", rel))
                self.rows[iid] = (path, True)
                parent_iid[rel] = iid
            else:
                if keyword and keyword not in os.path.basename(fpath).lower():
                    continue
                if not self._passes_filters(fpath):
                    continue
                size, _ = file_info(fpath)
                mark = CHECKED if fpath in self.selected else UNCHECKED
                tag = "dup" if fpath in self.dup_paths else ""
                icon = self._file_icon(fpath)
                indent = "    " * depth
                display = indent + icon + os.path.basename(fpath)
                iid = self.tree.insert(pid, tk.END, text=display,
                                       values=(mark, display, self._fmt_size(size), rel),
                                       tags=(tag,) if tag else ())
                self.rows[iid] = (fpath, False)
        self.update_status()

    def _file_icon(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext in IMAGE_EXTS: return "🖼️ "
        if ext in PDF_EXTS: return "📕 "
        if ext in TEXT_EXTS: return "📄 "
        if ext in (".zip", ".tar", ".gz", ".rar", ".7z"): return "📦 "
        if ext in (".mp3", ".wav", ".flac", ".ogg"): return "🎵 "
        if ext in (".mp4", ".mkv", ".avi", ".mov"): return "🎬 "
        if ext in (".exe", ".msi", ".bat", ".sh"): return "⚙️ "
        return "📄 "

    def _fmt_size(self, size):
        if size < 1024: return f"{size} o"
        if size < 1024 * 1024: return f"{size / 1024:.1f} Ko"
        return f"{size / (1024 * 1024):.1f} Mo"

    def dir_mark(self, dirpath):
        prefix = os.path.abspath(dirpath) + os.sep
        sub = [f for f in self._files_cache if os.path.abspath(f).startswith(prefix)]
        return CHECKED if sub and all(f in self.selected for f in sub) else UNCHECKED

    def files_under(self, dirpath):
        prefix = os.path.abspath(dirpath) + os.sep
        return [f for f in self._files_cache if os.path.abspath(f).startswith(prefix)]

    def on_click(self, event):
        iid = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        if iid and iid in self.rows and col == "#1":
            self.toggle(iid)

    def toggle_selected_rows(self):
        for iid in list(self.tree.selection()):
            if iid in self.rows:
                self.toggle(iid)

    def toggle(self, iid):
        if iid not in self.rows:
            return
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
            self.selected = set(self._files_cache)
            self.refresh_marks()

    def uncheck_all(self):
        self.selected.clear()
        self.refresh_marks()

    def update_status(self):
        n = len(self.selected)
        total = sum(file_info(f)[0] for f in self.selected)
        self.status_var.set(f"☑ {n} fichier(s) — {self._fmt_size(total)}")

    def show_preview(self):
        sel = self.tree.selection()
        self.preview_info.configure(state=tk.NORMAL)
        self.preview_info.delete("1.0", tk.END)
        self._preview_photo = None
        if not sel or sel[0] not in self.rows:
            self.preview_img_label.configure(image="", text="🖼️")
            self.preview_name.configure(text="Aucun fichier sélectionné")
            self.preview_info.insert(tk.END, "Sélectionnez un fichier pour voir le rendu.")
            self.preview_info.configure(state=tk.DISABLED)
            return
        path, is_dir = self.rows[sel[0]]
        if is_dir:
            sub = self.files_under(path)
            self.preview_img_label.configure(image="", text="📁")
            self.preview_name.configure(text=os.path.basename(path) + "/")
            total = sum(file_info(f)[0] for f in sub)
            self.preview_info.insert(tk.END, f"📁 Dossier\n\n{len(sub)} fichier(s) — {self._fmt_size(total)}")
        else:
            size, mtime = file_info(path)
            ext = os.path.splitext(path)[1].lower()
            icon = self._file_icon(path).strip()
            self.preview_name.configure(text=os.path.basename(path))
            info = f"{icon} {ext or 'fichier'}\nTaille : {self._fmt_size(size)}\n"
            info += f"Modifié : {datetime.fromtimestamp(mtime).strftime('%d/%m/%Y %H:%M')}\n"
            if path in self.dup_paths:
                info += "\n⚠️ DOUBLON\n"
            if ext in IMAGE_EXTS and HAS_PIL:
                photo = make_thumbnail(path)
                if photo:
                    self._preview_photo = photo
                    self.preview_img_label.configure(image=photo, text="")
                    try:
                        with Image.open(path) as img:
                            info += f"Dimensions : {img.width}×{img.height}px\nFormat : {img.format or '?'}\n"
                    except Exception:
                        pass
                else:
                    self.preview_img_label.configure(image="", text="🖼️")
            elif ext in PDF_EXTS:
                photo = make_pdf_thumbnail(path) if HAS_FITZ else None
                if photo:
                    self._preview_photo = photo
                    self.preview_img_label.configure(image=photo, text="")
                    try:
                        doc = fitz.open(path)
                        info += f"📕 PDF — {doc.page_count} page(s)\n"
                        text = doc[0].get_text()[:500]
                        if text.strip():
                            info += f"\n─── Page 1 ───\n{text}"
                    except Exception:
                        pass
                else:
                    self.preview_img_label.configure(image="", text="📕")
                    info += f"\n📕 PDF ({self._fmt_size(size)})" + ("\n(PyMuPDF non installé pour l'aperçu)" if not HAS_FITZ else "")
            else:
                self.preview_img_label.configure(image="", text=icon if icon else "📄")
            if ext in TEXT_EXTS:
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        info += f"\n─── Extrait ───\n{f.read(1500)}"
                except OSError:
                    pass
            self.preview_info.insert(tk.END, info)
        self.preview_info.configure(state=tk.DISABLED)

    def _get_printer_options(self):
        printer = self.printer_var.get()
        if printer == "(Imprimante par défaut)" or not printer:
            printer = None
        profile = PRINT_PROFILES.get(self.profile_var.get(), {})
        return printer, profile

    def start_print(self):
        if not self.selected:
            messagebox.showinfo("PrintFolder", "Aucun fichier coché.")
            return
        n = len(self.selected)
        total = sum(file_info(f)[0] for f in self.selected)
        printer, _ = self._get_printer_options()
        dest = printer or "imprimante par défaut"
        if not messagebox.askyesno("Confirmation",
                                   f"🖨️ Imprimer {n} fichier(s) ({self._fmt_size(total)})\nsur : {dest} ?"):
            return
        self._enqueue_print(sorted(self.selected))

    def start_pdf_export(self):
        if not self.selected:
            messagebox.showinfo("PrintFolder", "Aucun fichier coché.")
            return
        out_dir = filedialog.askdirectory(title="Dossier de destination des PDF")
        if not out_dir:
            return
        files = sorted(self.selected)
        self._pdf_done = 0
        self._pdf_result = None
        self.progress.configure(maximum=len(files), value=0)
        self.progress.pack(fill=tk.X, padx=12, pady=(4, 0))
        threading.Thread(target=self._pdf_worker, args=(files, out_dir), daemon=True).start()
        self._poll_pdf(len(files))

    def _pdf_worker(self, files, out_dir):
        ok, ko = 0, []
        for f in files:
            success, result = export_to_pdf(f, out_dir)
            if success:
                ok += 1
            else:
                ko.append((os.path.relpath(f, self.root_dir) if self.root_dir else f, result))
            self._pdf_done += 1
        self._pdf_result = (ok, ko, out_dir)

    def _poll_pdf(self, total):
        if self._pdf_result is not None:
            ok, ko, out_dir = self._pdf_result
            self._pdf_result = None
            self.progress.pack_forget()
            msg = f"✅ {ok} PDF exporté(s) dans :\n{out_dir}\nÉchecs : {len(ko)}"
            for rel, err in ko:
                msg += f"\n  ❌ {rel} : {err}"
            messagebox.showinfo("Export PDF", msg)
            return
        self.progress.configure(value=self._pdf_done)
        self.status_var.set(f"📄 Export PDF... {self._pdf_done}/{total}")
        self.after(200, lambda: self._poll_pdf(total))

    def _enqueue_print(self, files):
        self.cancel_print = False
        printer, options = self._get_printer_options()
        for f in files:
            self.print_queue.put((f, printer, options))
        save_queue([f for f, _, _ in list(self.print_queue.queue)])
        self.progress.configure(maximum=len(files), value=0)
        self.progress.pack(fill=tk.X, padx=12, pady=(4, 0))
        self.print_thread = threading.Thread(target=self._print_worker, daemon=True)
        self.print_thread.start()
        self._poll_print()

    def _print_worker(self):
        ok, ko = 0, []
        remaining = []
        while not self.cancel_print:
            try:
                f, printer, options = self.print_queue.get_nowait()
            except queue.Empty:
                break
            success, err = send_to_printer(f, printer, options)
            if success:
                ok += 1
            else:
                ko.append((os.path.relpath(f, self.root_dir) if self.root_dir else f, err))
                remaining.append(f)
        self._print_result = (ok, ko, remaining)

    def _poll_print(self):
        if self.print_thread and self.print_thread.is_alive():
            done = int(self.progress.cget("maximum")) - self.print_queue.qsize()
            self.progress.configure(value=done)
            n = int(self.progress.cget("maximum"))
            self.status_var.set(f"🖨️ Impression... {done}/{n}")
            self.after(200, self._poll_print)
        else:
            ok, ko, remaining = getattr(self, "_print_result", (0, [], []))
            self.progress.pack_forget()
            save_queue(remaining)
            self._record_history(ok, ko)
            self.update_status()
            icon = "✅" if not ko else "⚠️"
            msg = f"{icon} Succès : {ok}\nÉchecs : {len(ko)}"
            for rel, err in ko:
                msg += f"\n  ❌ {rel} : {err}"
            messagebox.showinfo("Récapitulatif", msg)

    def _resume_queue(self, pending):
        valid = [f for f in pending if os.path.isfile(f)]
        if not valid:
            save_queue([])
            return
        if messagebox.askyesno("File d'attente reprise",
                               f"{len(valid)} fichier(s) étaient en attente d'impression.\nReprendre ?"):
            self._enqueue_print(valid)
        else:
            save_queue([])

    def _record_history(self, ok, ko):
        entry = {
            "date": datetime.now().isoformat(timespec="seconds"),
            "dossier": self.root_dir,
            "nb_fichiers": len(self.selected),
            "succes": ok,
            "echecs": len(ko),
            "imprimante": self.printer_var.get(),
            "profil": self.profile_var.get(),
        }
        impressions = self.history.setdefault("impressions", [])
        impressions.insert(0, entry)
        del impressions[50:]
        save_history(self.history)

    def show_history(self):
        win = tk.Toplevel(self)
        win.title("📜 Historique")
        win.geometry("680x450")
        t = THEMES[self.cfg["theme"]]
        win.configure(bg=t["bg"])
        txt = tk.Text(win, wrap=tk.WORD, padx=12, pady=12, font=("Segoe UI", 10),
                      bg=t["preview_bg"], fg=t["card_fg"])
        txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        for e in self.history.get("impressions", []):
            icon = "✅" if e.get("echecs", 0) == 0 else "⚠️"
            dossier = e.get("dossier") or "?"
            txt.insert(tk.END,
                       f"{icon} {e.get('date', '?')} — {os.path.basename(dossier)}\n"
                       f"   {e.get('nb_fichiers', 0)} fic. · {e.get('succes', 0)} OK · {e.get('echecs', 0)} éch."
                       f" · 🖨️ {e.get('imprimante', '?')} · ⚙️ {e.get('profil', '?')}\n\n")
        if not self.history.get("impressions"):
            txt.insert(tk.END, "Aucune impression enregistrée.")
        txt.configure(state=tk.DISABLED)

    def on_close(self):
        self.cfg["sort"] = self.sort_var.get()
        self.cfg["window_geometry"] = self.geometry()
        self.cfg["printer"] = self.printer_var.get()
        self.cfg["profile"] = self.profile_var.get()
        save_config(self.cfg)
        if self.print_thread and self.print_thread.is_alive():
            self.cancel_print = True
            remaining = [f for f, _, _ in list(self.print_queue.queue)]
            save_queue(remaining)
        self.destroy()


if __name__ == "__main__":
    PrintFolderApp().mainloop()
