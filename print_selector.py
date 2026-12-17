#!/usr/bin/env python3
"""Programme d'impression de fichiers d'un dossier avec arborescence interactive."""

import os
import platform
import subprocess
import sys
from functools import lru_cache


@lru_cache(maxsize=8192)
def file_info(path):
    """Taille et mtime d'un fichier, avec cache pour éviter les appels stat répétés."""
    try:
        st = os.stat(path)
        return st.st_size, st.st_mtime
    except OSError:
        return 0, 0


def gather_entries(root):
    """Retourne la liste des fichiers (chemins absolus) sous root, récursivement."""
    files = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            files.append(os.path.join(dirpath, name))
    return files


def sort_files(files, criterion):
    if criterion == "taille":
        return sorted(files, key=lambda p: file_info(p)[0], reverse=True)
    if criterion == "date":
        return sorted(files, key=lambda p: file_info(p)[1], reverse=True)
    return sorted(files, key=lambda p: os.path.basename(p).lower())


def build_tree(root, files):
    """Construit un arbre affichable : liste de (profondeur, chemin, est_dossier)."""
    order = {os.path.abspath(f): i for i, f in enumerate(files)}
    entries = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        depth = os.path.relpath(dirpath, root).count(os.sep)
        if dirpath != root:
            entries.append((depth, dirpath, True))
        for name in sorted(filenames, key=lambda n: order.get(os.path.abspath(os.path.join(dirpath, n)), 0)):
            entries.append((depth + 1, os.path.join(dirpath, name), False))
    return entries


def files_under_dir(root, dirpath, files):
    prefix = os.path.abspath(dirpath) + os.sep
    return [f for f in files if os.path.abspath(f).startswith(prefix)]


def print_tree(root, entries, selected, keyword=None):
    print("\n" + "=" * 60)
    print("ARBORESCENCE DU DOSSIER : " + os.path.abspath(root))
    if keyword:
        print("FILTRE ACTIF : " + repr(keyword))
    print("=" * 60)
    visible = []
    for idx, (depth, path, is_dir) in enumerate(entries, start=1):
        rel = os.path.relpath(path, root)
        if keyword and not is_dir and keyword.lower() not in os.path.basename(path).lower():
            continue
        if keyword and is_dir and not any(
            keyword.lower() in os.path.basename(f).lower()
            for f in files_under_dir(root, path, [e[1] for e in entries if not e[2]])
        ):
            continue
        visible.append((idx, depth, path, is_dir))
        indent = "    " * depth
        if is_dir:
            sub = files_under_dir(root, path, [f for f in selected_all_files(root, entries)])
            mark = "[x]" if sub and all(f in selected for f in sub) else "[ ]"
            print(f"{idx:>4}. {mark} {indent}[DOSSIER] {os.path.basename(path)}/")
        else:
            mark = "[x]" if path in selected else "[ ]"
            size, _ = file_info(path)
            print(f"{idx:>4}. {mark} {indent}{os.path.basename(path)}  ({size} o)")
    if not visible:
        print("(aucun élément à afficher)")
    return {idx: path for idx, _d, path, _d2 in visible}


def selected_all_files(root, entries):
    return [path for _d, path, is_dir in entries if not is_dir]


def list_printers():
    """Retourne la liste des imprimantes disponibles sous forme de liste de noms."""
    system = platform.system()
    printers = []
    try:
        if system == "Windows":
            try:
                import win32print
                for p in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS):
                    printers.append(p[2])
            except ImportError:
                printers.append("(Imprimante par défaut)")
        else:
            result = subprocess.run(["lpstat", "-p"], capture_output=True, text=True)
            for line in result.stdout.splitlines():
                if line.startswith("printer "):
                    name = line.split()[1]
                    if name and not name.endswith(":"):
                        printers.append(name.rstrip(":"))
    except Exception:
        pass
    return printers or ["(Imprimante par défaut)"]


def send_to_printer(path, printer=None, options=None):
    """Envoie un fichier à l'imprimante. printer=None = défaut. options = dict CUPS (sides, number-up...)."""
    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(path, "print")
        elif system == "Darwin":
            cmd = ["lpr"]
            if printer:
                cmd += ["-P", printer]
            if options:
                for k, v in options.items():
                    cmd += ["-o", f"{k}={v}"]
            cmd.append(path)
            subprocess.run(cmd, check=True)
        else:
            cmd = ["lp"]
            if printer:
                cmd += ["-d", printer]
            if options:
                for k, v in options.items():
                    cmd += ["-o", f"{k}={v}"]
            cmd.append(path)
            subprocess.run(cmd, check=True)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def export_to_pdf(path, output_dir):
    """Convertit/imprime un fichier vers un PDF dans output_dir. Retourne (succès, chemin_ou_erreur)."""
    system = platform.system()
    os.makedirs(output_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(path))[0] + ".pdf"
    out = os.path.join(output_dir, base)
    try:
        if system == "Windows":
            return False, "Impression PDF non supportée nativement sous Windows (utiliser une imprimante PDF virtuelle)"
        cmd = ["lp", "-d", "PDF", path] if system == "Darwin" else None
        if system != "Darwin":
            cups_pdf = None
            for candidate in ["/usr/sbin/cupsfilter", "cupsfilter"]:
                try:
                    subprocess.run([candidate, "--version"], capture_output=True)
                    cups_pdf = candidate
                    break
                except FileNotFoundError:
                    continue
            if cups_pdf:
                subprocess.run([cups_pdf, "-m", "application/pdf", "-p", path], check=True,
                               stdout=open(out, "wb"), stderr=subprocess.DEVNULL)
                return True, out
            result = subprocess.run(["lp", "-d", "PDF", path], capture_output=True, text=True)
            if result.returncode == 0:
                return True, out
            return False, result.stderr.strip() or "Imprimante PDF (CUPS-PDF) non disponible"
        else:
            subprocess.run(cmd, check=True)
            return True, out
    except Exception as exc:
        return False, str(exc)


PRINT_PROFILES = {
    "Standard": {},
    "Recto-verso": {"sides": "two-sided-long-edge"},
    "Recto seul": {"sides": "one-sided"},
    "2 pages/feuille": {"number-up": "2"},
    "4 pages/feuille": {"number-up": "4"},
    "N&B": {"ColorModel": "Gray"},
    "Brouillon": {"print-quality": "draft"},
    "Haute qualité": {"print-quality": "high"},
}


def main():
    print("=== Imprimeur de fichiers ===")
    root = input("Chemin du dossier racine : ").strip().strip('"')
    if not os.path.isdir(root):
        print("Erreur : dossier introuvable.")
        sys.exit(1)
    root = os.path.abspath(root)

    criterion = "nom"
    keyword = None
    selected = set()

    while True:
        files = sort_files(gather_entries(root), criterion)
        entries = build_tree(root, files)
        index = print_tree(root, entries, selected, keyword)
        print("\nCommandes : numéro = cocher/décocher | a = tout | n = rien | "
              "r = recherche | t = tri (nom/taille/date) | v = valider | q = quitter")
        cmd = input("Votre choix : ").strip().lower()
        if cmd == "q":
            print("Au revoir.")
            return
        if cmd == "a":
            selected = set(files)
        elif cmd == "n":
            selected.clear()
        elif cmd == "r":
            keyword = input("Mot-clé (vide pour tout afficher) : ").strip() or None
        elif cmd == "t":
            c = input("Tri par (nom/taille/date) : ").strip().lower()
            if c in ("nom", "taille", "date"):
                criterion = c
        elif cmd == "v":
            if not selected:
                print("Aucun fichier coché.")
                continue
            total_size = sum(file_info(f)[0] for f in selected)
            print(f"\nPrévisualisation : {len(selected)} fichier(s) coché(s), "
                  f"taille totale = {total_size} o ({total_size / 1024:.1f} Ko).")
            confirm = input("Lancer l'impression ? (o/n) : ").strip().lower()
            if confirm != "o":
                continue
            ok, ko = 0, []
            for f in sorted(selected):
                print(f"Impression de {os.path.relpath(f, root)} ...", end=" ")
                success, err = send_to_printer(f)
                if success:
                    ok += 1
                    print("OK")
                else:
                    ko.append((f, err))
                    print("ÉCHEC")
            print("\n--- Récapitulatif ---")
            print(f"Imprimés avec succès : {ok}")
            print(f"Échecs : {len(ko)}")
            for f, err in ko:
                print(f"  - {os.path.relpath(f, root)} : {err}")
            return
        elif cmd.isdigit() and int(cmd) in index:
            path = index[int(cmd)]
            entry = next(e for e in entries if e[1] == path)
            if entry[2]:
                sub = files_under_dir(root, path, files)
                if sub and all(f in selected for f in sub):
                    selected.difference_update(sub)
                else:
                    selected.update(sub)
            else:
                if path in selected:
                    selected.discard(path)
                else:
                    selected.add(path)
        else:
            print("Commande inconnue.")


if __name__ == "__main__":
    main()
