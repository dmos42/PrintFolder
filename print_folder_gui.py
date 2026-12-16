#!/usr/bin/env python3
"""PrintFolder - interface graphique (tkinter) pour imprimer les fichiers coches d'un dossier."""

import hashlib
import json
import os
import platform
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from print_selector import file_info, gather_entries, send_to_printer, sort_files

UNCHECKED = "☐"
CHECKED = "☑"

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "printfolder")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
HISTORY_FILE = os.path.join(CONFIG_DIR, "history.json")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
TEXT_EXTS = {".txt", ".md", ".py", ".json", ".csv", ".xml", ".html", ".css", ".js", ".log", ".yml", ".yaml", ".ini", ".cfg"}


def load_config():
    defaults = {
        "theme": "clair",
        "sort": "nom",
        "recent_dirs": [],
        "window_geometry": "1000x650",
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
    """Retourne un dict hash -> liste de chemins (doublons uniquement)."""
    by_hash = {}
    for f in files:
        digest = md5_of(f)
        if digest:
            by_hash.setdefault(digest, []).append(f)
    return {h: paths for h, paths in by_hash.items() if len(paths) > 1}


THEMES = {
    "clair": {
        "bg": "#ffffff", "fg": "#1a1a1a", "tree_bg": "#ffffff", "tree_fg": "#1a1a1a",
        "select_bg": "#0078d4", "select_fg": "#ffffff", "entry_bg": "#ffffff", "entry_fg": "#1a1a1a",
        "status_bg": "#f0f0f0", "status_fg": "#333333", "accent": "#0078d4", "duplicate": "#fff3cd",
    },
    "sombre": {
        "bg": "#1e1e2e", "fg": "#cdd6f4", "tree_bg": "#181825", "tree_fg": "#cdd6f4",
        "select_bg": "#89b4fa", "select_fg": "#11111b", "entry_bg": "#313244", "entry_fg": "#cdd6f4",
        "status_bg": "#181825", "status_fg": "#a6adc8", "accent": "#89b4fa", "duplicate": "#45475a",
    },
}


class PrintFolderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.history = load_history()
        self.title("PrintFolder - Imprimeur de fichiers")
        self.geometry(self.cfg.get("window_geometry", "1000x650"))

        self.root_dir = None
        self.selected = set()
        self.rows = {}
        self.duplicates = {}
        self.dup_paths = set()
        self.print_queue = queue.Queue()
        self.print_thread = None
        self.print_paused = False
        self.cancel_print = False

        self._build_menu()
        self._build_ui()
        self.apply_theme(self.cfg.get("theme", "clair"))

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_menu(self):
        menubar = tk.Menu(self)
        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="Ouvrir un dossier...", command=self.choose_dir)
        m_file.add_separator()
        m_file.add_command(label="Quitter", command=self.on_close)
        menubar.add_cascade(label="Fichier", menu=m_file)

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label="Thème clair", command=lambda: self.set_theme("clair"))
        m_view.add_command(label="Thème sombre", command=lambda: self.set_theme("sombre"))
        menubar.add_cascade(label="Affichage", menu=m_view)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="Détecter les doublons", command=self.detect_duplicates)
        m_tools.add_command(label="Afficher l'historique", command=self.show_history)
        menubar.add_cascade(label="Outils", menu=m_tools)

        self.config(menu=menubar)

    def _build_ui(self):
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=8, pady=6)

        ttk.Label(top, text="Dossier :").pack(side=tk.LEFT)
        self.path_var = tk.StringVar()
        self.path_entry = ttk.Entry(top, textvariable=self.path_var, width=50)
        self.path_entry.pack(side=tk.LEFT, padx=4)
        self.path_entry.bind("<Return>", lambda _e: self.reload())
        ttk.Button(top, text="Parcourir...", command=self.choose_dir).pack(side=tk.LEFT)
        ttk.Button(top, text="Charger", command=self.reload).pack(side=tk.LEFT, padx=4)

        self.drop_label = ttk.Label(top, text="⬇ Glissez un dossier ici", relief="sunken", padding=4)
        self.drop_label.pack(side=tk.LEFT, padx=8)
        self.drop_label.bind("<Button-1>", lambda _e: self.choose_dir())

        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=8)
        ttk.Label(bar, text="Recherche :").pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.reload())
        ttk.Entry(bar, textvariable=self.search_var, width=18).pack(side=tk.LEFT, padx=4)

        ttk.Label(bar, text="Tri :").pack(side=tk.LEFT, padx=(8, 0))
        self.sort_var = tk.StringVar(value=self.cfg.get("sort", "nom"))
        self.sort_var.trace_add("write", lambda *_: self.reload())
        ttk.Combobox(bar, textvariable=self.sort_var, values=["nom", "taille", "date"],
                     state="readonly", width=8).pack(side=tk.LEFT, padx=4)

        ttk.Button(bar, text="Tout cocher", command=self.check_all).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(bar, text="Tout décocher", command=self.uncheck_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Doublons", command=self.detect_duplicates).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Imprimer", command=self.start_print).pack(side=tk.RIGHT)

        filter_frame = ttk.Frame(self)
        filter_frame.pack(fill=tk.X, padx=8, pady=(2, 0))
        ttk.Label(filter_frame, text="Filtres :").pack(side=tk.LEFT)
        ttk.Label(filter_frame, text="Ext :").pack(side=tk.LEFT, padx=(6, 0))
        self.ext_var = tk.StringVar()
        self.ext_var.trace_add("write", lambda *_: self.reload())
        ttk.Entry(filter_frame, textvariable=self.ext_var, width=12).pack(side=tk.LEFT, padx=2)
        ttk.Label(filter_frame, text="Taille min (Ko) :").pack(side=tk.LEFT, padx=(6, 0))
        self.minsize_var = tk.StringVar()
        self.minsize_var.trace_add("write", lambda *_: self.reload())
        ttk.Entry(filter_frame, textvariable=self.minsize_var, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Label(filter_frame, text="Taille max (Ko) :").pack(side=tk.LEFT, padx=(6, 0))
        self.maxsize_var = tk.StringVar()
        self.maxsize_var.trace_add("write", lambda *_: self.reload())
        ttk.Entry(filter_frame, textvariable=self.maxsize_var, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Label(filter_frame, text="Modifié après (AAAA-MM-JJ) :").pack(side=tk.LEFT, padx=(6, 0))
        self.date_var = tk.StringVar()
        self.date_var.trace_add("write", lambda *_: self.reload())
        ttk.Entry(filter_frame, textvariable=self.date_var, width=10).pack(side=tk.LEFT, padx=2)

        main_pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

        tree_frame = ttk.Frame(main_pane)
        main_pane.add(tree_frame, weight=3)
        self.tree = ttk.Treeview(tree_frame, columns=("check", "name", "size", "path"),
                                 show="headings", selectmode="extended")
        self.tree.heading("check", text="")
        self.tree.heading("name", text="Nom")
        self.tree.heading("size", text="Taille (o)")
        self.tree.heading("path", text="Chemin relatif")
        self.tree.column("check", width=40, anchor=tk.CENTER)
        self.tree.column("name", width=220)
        self.tree.column("size", width=90, anchor=tk.E)
        self.tree.column("path", width=320)
        vsb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<ButtonRelease-1>", self.on_click)
        self.tree.bind("<space>", lambda _e: self.toggle_selected_rows())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_preview())

        preview_frame = ttk.Frame(main_pane)
        main_pane.add(preview_frame, weight=1)
        ttk.Label(preview_frame, text="Aperçu :").pack(anchor=tk.W)
        self.preview_text = tk.Text(preview_frame, wrap=tk.WORD, width=35, height=20,
                                    state=tk.DISABLED, relief="sunken")
        self.preview_text.pack(fill=tk.BOTH, expand=True, pady=4)
        self.preview_image_label = ttk.Label(preview_frame, text="(image)")
        self.preview_image_label.pack(fill=tk.BOTH, expand=True)

        bottom = ttk.Frame(self)
        bottom.pack(fill=tk.X, padx=8, pady=4)
        self.progress = ttk.Progressbar(bottom, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(0, 2))
        self.progress.pack_forget()
        self.status_var = tk.StringVar(value="Aucun dossier chargé.")
        self.status_label = ttk.Label(bottom, textvariable=self.status_var, anchor=tk.W)
        self.status_label.pack(fill=tk.X)

    def apply_theme(self, theme_name):
        self.cfg["theme"] = theme_name
        t = THEMES.get(theme_name, THEMES["clair"])
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        self.configure(bg=t["bg"])
        style.configure(".", background=t["bg"], foreground=t["fg"], fieldbackground=t["entry_bg"])
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabel", background=t["bg"], foreground=t["fg"])
        style.configure("TButton", background=t["bg"], foreground=t["fg"])
        style.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"])
        style.configure("Treeview", background=t["tree_bg"], foreground=t["tree_fg"], fieldbackground=t["tree_bg"])
        style.configure("Treeview.Heading", background=t["status_bg"], foreground=t["fg"])
        style.map("Treeview", background=[("selected", t["select_bg"])], foreground=[("selected", t["select_fg"])])
        style.configure("Horizontal.TProgressbar", background=t["accent"])
        self.preview_text.configure(bg=t["entry_bg"], fg=t["entry_fg"], insertbackground=t["fg"])

    def set_theme(self, name):
        self.apply_theme(name)
        save_config(self.cfg)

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
        hist_recent = self.history.setdefault("recent_dirs", [])
        if path not in hist_recent:
            hist_recent.insert(0, path)
            del hist_recent[10:]
            save_history(self.history)

    def detect_duplicates(self):
        if not self.root_dir:
            return
        files = gather_entries(self.root_dir)
        self.status_var.set("Calcul des doublons (MD5)...")
        self.update_idletasks()
        self.duplicates = find_duplicates(files)
        self.dup_paths = {p for paths in self.duplicates.values() for p in paths}
        n = len(self.dup_paths)
        self.status_var.set(f"{n} fichier(s) en double détecté(s).")
        self.reload()
        if self.duplicates:
            msg = f"{len(self.duplicates)} groupe(s) de doublons ({n} fichiers) :\n\n"
            for h, paths in list(self.duplicates.items())[:10]:
                msg += f"• {os.path.basename(paths[0])} ×{len(paths)}\n"
                for p in paths:
                    msg += f"    {os.path.relpath(p, self.root_dir)}\n"
            if len(self.duplicates) > 10:
                msg += f"... et {len(self.duplicates) - 10} autre(s) groupe(s)"
            messagebox.showinfo("Doublons détectés", msg)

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
                iid = self.tree.insert(pid, tk.END, text=os.path.basename(dirpath) + "/",
                                       values=(self.dir_mark(dirpath), os.path.basename(dirpath) + "/", "", rel_dir))
                self.rows[iid] = (dirpath, True)
                parent_iid[rel_dir] = iid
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
                iid = self.tree.insert(pid, tk.END, text=os.path.basename(f),
                                       values=(mark, os.path.basename(f), str(size), os.path.relpath(f, self.root_dir)),
                                       tags=(tag,) if tag else ())
                self.rows[iid] = (f, False)
        if self.dup_paths:
            self.tree.tag_configure("dup", background=THEMES[self.cfg["theme"]]["duplicate"])
        self.update_status()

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
        self.status_var.set(f"{n} fichier(s) coché(s) — taille totale : {total} o ({total / 1024:.1f} Ko)")

    def show_preview(self):
        sel = self.tree.selection()
        self.preview_text.configure(state=tk.NORMAL)
        self.preview_text.delete("1.0", tk.END)
        if not sel:
            self.preview_text.insert(tk.END, "(sélectionnez un fichier)")
            self.preview_text.configure(state=tk.DISABLED)
            return
        iid = sel[0]
        if iid not in self.rows:
            self.preview_text.configure(state=tk.DISABLED)
            return
        path, is_dir = self.rows[iid]
        if is_dir:
            sub = self.files_under(path)
            self.preview_text.insert(tk.END, f"Dossier : {os.path.basename(path)}\n{len(sub)} fichier(s)")
        else:
            size, mtime = file_info(path)
            ext = os.path.splitext(path)[1].lower()
            self.preview_text.insert(tk.END, f"{os.path.basename(path)}\n")
            self.preview_text.insert(tk.END, f"Taille : {size} o ({size/1024:.1f} Ko)\n")
            self.preview_text.insert(tk.END, f"Modifié : {datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')}\n")
            self.preview_text.insert(tk.END, f"Type : {ext or 'inconnu'}\n")
            if path in self.dup_paths:
                self.preview_text.insert(tk.END, "\n⚠ DOUBLON détecté\n")
            if ext in TEXT_EXTS:
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        content = f.read(2000)
                    self.preview_text.insert(tk.END, f"\n--- Extrait ---\n{content}")
                except OSError:
                    pass
            elif ext in IMAGE_EXTS:
                self.preview_text.insert(tk.END, "\n(image — aperçu texte non disponible sans Pillow)")
        self.preview_text.configure(state=tk.DISABLED)

    def start_print(self):
        if not self.selected:
            messagebox.showinfo("PrintFolder", "Aucun fichier coché.")
            return
        n = len(self.selected)
        total = sum(file_info(f)[0] for f in self.selected)
        if not messagebox.askyesno("Confirmation",
                                   f"Imprimer {n} fichier(s) (taille totale {total / 1024:.1f} Ko) ?"):
            return
        self.cancel_print = False
        self.print_paused = False
        for f in sorted(self.selected):
            self.print_queue.put(f)
        self.progress.configure(maximum=n, value=0)
        self.progress.pack(fill=tk.X, pady=(0, 2))
        self.print_thread = threading.Thread(target=self._print_worker, daemon=True)
        self.print_thread.start()
        self._poll_print()

    def _print_worker(self):
        ok, ko = 0, []
        while True:
            if self.cancel_print:
                break
            while self.print_paused and not self.cancel_print:
                threading.Event().wait(0.2)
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
            done = self.progress.cget("maximum") - self.print_queue.qsize()
            self.progress.configure(value=done)
            total = sum(file_info(f)[0] for f in self.selected)
            n = len(self.selected)
            self.status_var.set(f"Impression en cours... {done}/{n} fichier(s)")
            self.after(200, self._poll_print)
        else:
            done = int(self.progress.cget("maximum")) - self.print_queue.qsize()
            self.progress.configure(value=done)
            result = getattr(self, "_print_result", (0, []))
            ok, ko = result
            self.progress.pack_forget()
            self._record_history(ok, ko)
            self.update_status()
            msg = f"Imprimés avec succès : {ok}\nÉchecs : {len(ko)}"
            for rel, err in ko:
                msg += f"\n- {rel} : {err}"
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
        win.title("Historique des impressions")
        win.geometry("600x400")
        txt = tk.Text(win, wrap=tk.WORD, padx=8, pady=8)
        txt.pack(fill=tk.BOTH, expand=True)
        impressions = self.history.get("impressions", [])
        if not impressions:
            txt.insert(tk.END, "Aucune impression enregistrée.")
        else:
            for e in impressions:
                txt.insert(tk.END,
                           f"{e['date']} — {os.path.basename(e.get('dossier') or '?')} : "
                           f"{e['nb_fichiers']} fichier(s), {e['succes']} OK, {e['echecs']} échec(s)\n")
        txt.configure(state=tk.DISABLED)

    def on_close(self):
        self.cfg["sort"] = self.sort_var.get()
        self.cfg["window_geometry"] = self.geometry()
        save_config(self.cfg)
        self.destroy()


if __name__ == "__main__":
    PrintFolderApp().mainloop()
