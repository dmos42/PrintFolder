#!/usr/bin/env python3
"""PrintFolder - interface graphique (tkinter) pour imprimer les fichiers coches d'un dossier."""

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from print_selector import file_info, gather_entries, send_to_printer, sort_files

UNCHECKED = "☐"
CHECKED = "☑"


class PrintFolderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PrintFolder - Imprimeur de fichiers")
        self.geometry("900x550")

        self.root_dir = None
        self.selected = set()
        self.rows = {}  # iid -> (path, est_dossier)

        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=8, pady=6)

        ttk.Label(top, text="Dossier :").pack(side=tk.LEFT)
        self.path_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.path_var, width=50).pack(side=tk.LEFT, padx=4)
        ttk.Button(top, text="Parcourir...", command=self.choose_dir).pack(side=tk.LEFT)
        ttk.Button(top, text="Charger", command=self.reload).pack(side=tk.LEFT, padx=4)

        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=8)
        ttk.Label(bar, text="Recherche :").pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.reload())
        ttk.Entry(bar, textvariable=self.search_var, width=20).pack(side=tk.LEFT, padx=4)
        ttk.Label(bar, text="Tri :").pack(side=tk.LEFT, padx=(12, 0))
        self.sort_var = tk.StringVar(value="nom")
        ttk.Combobox(bar, textvariable=self.sort_var, values=["nom", "taille", "date"],
                     state="readonly", width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Tout cocher", command=self.check_all).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Button(bar, text="Tout décocher", command=self.uncheck_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Imprimer la sélection", command=self.print_selected).pack(side=tk.RIGHT)

        tree_frame = ttk.Frame(self)
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)
        self.tree = ttk.Treeview(tree_frame, columns=("check", "name", "size", "path"),
                                 show="headings", selectmode="extended")
        self.tree.heading("check", text="")
        self.tree.heading("name", text="Nom")
        self.tree.heading("size", text="Taille (o)")
        self.tree.heading("path", text="Chemin relatif")
        self.tree.column("check", width=40, anchor=tk.CENTER)
        self.tree.column("name", width=220)
        self.tree.column("size", width=90, anchor=tk.E)
        self.tree.column("path", width=380)
        vsb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<ButtonRelease-1>", self.on_click)
        self.tree.bind("<space>", lambda _e: self.toggle_selected_rows())

        self.status_var = tk.StringVar(value="Aucun dossier chargé.")
        ttk.Label(self, textvariable=self.status_var, anchor=tk.W).pack(fill=tk.X, padx=8, pady=4)

    def choose_dir(self):
        d = filedialog.askdirectory()
        if d:
            self.path_var.set(d)
            self.reload()

    def reload(self):
        root = self.path_var.get().strip().strip('"')
        if not root or not os.path.isdir(root):
            return
        self.root_dir = os.path.abspath(root)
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
                size, _ = file_info(f)
                mark = CHECKED if f in self.selected else UNCHECKED
                iid = self.tree.insert(pid, tk.END, text=os.path.basename(f),
                                       values=(mark, os.path.basename(f), str(size), os.path.relpath(f, self.root_dir)))
                self.rows[iid] = (f, False)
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

    def print_selected(self):
        if not self.selected:
            messagebox.showinfo("PrintFolder", "Aucun fichier coché.")
            return
        n = len(self.selected)
        total = sum(file_info(f)[0] for f in self.selected)
        if not messagebox.askyesno("Confirmation",
                                   f"Imprimer {n} fichier(s) (taille totale {total / 1024:.1f} Ko) ?"):
            return
        ok, ko = 0, []
        for f in sorted(self.selected):
            self.status_var.set(f"Impression de {os.path.relpath(f, self.root_dir)} ...")
            self.update_idletasks()
            success, err = send_to_printer(f)
            if success:
                ok += 1
            else:
                ko.append((os.path.relpath(f, self.root_dir), err))
        self.update_status()
        msg = f"Imprimés avec succès : {ok}\nÉchecs : {len(ko)}"
        for rel, err in ko:
            msg += f"\n- {rel} : {err}"
        messagebox.showinfo("Récapitulatif", msg)


if __name__ == "__main__":
    PrintFolderApp().mainloop()
