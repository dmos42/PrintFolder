"""Tests unitaires pour print_selector."""

import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from print_selector import (PRINT_PROFILES, build_tree, export_to_pdf, file_info,
                            files_under_dir, gather_entries,
                            list_printers, send_to_printer, sort_files)


@pytest.fixture
def demo_tree():
    """Crée une arborescence temporaire de test."""
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "sous_dossier"))
        os.makedirs(os.path.join(tmp, "autre"))
        os.makedirs(os.path.join(tmp, "sous_dossier", "profond"))
        files = {
            "a.txt": "contenu A",
            "b.md": "# Titre\ntexte",
            "sous_dossier/c.txt": "contenu C",
            "sous_dossier/profond/e.txt": "profond",
            "autre/d.txt": "contenu D identique",
            "autre/d_copy.txt": "contenu D identique",
        }
        for rel, content in files.items():
            path = os.path.join(tmp, rel)
            with open(path, "w") as f:
                f.write(content)
        yield tmp


class TestGatherEntries:
    def test_returns_all_files(self, demo_tree):
        files = gather_entries(demo_tree)
        assert len(files) == 6
        assert all(os.path.isabs(f) for f in files)

    def test_empty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            assert gather_entries(tmp) == []

    def test_nonexistent_dir(self):
        assert gather_entries("/nonexistent/dir/xyz") == []


class TestFileInfo:
    def test_existing_file(self, demo_tree):
        path = os.path.join(demo_tree, "a.txt")
        size, mtime = file_info(path)
        assert size == len("contenu A")
        assert mtime > 0

    def test_missing_file(self):
        size, mtime = file_info("/nonexistent/path/file.txt")
        assert size == 0
        assert mtime == 0

    def test_cache(self, demo_tree):
        file_info.cache_clear()
        path = os.path.join(demo_tree, "a.txt")
        file_info(path)
        file_info(path)
        assert file_info.cache_info().hits >= 1

    def test_cache_clear(self):
        file_info.cache_clear()
        assert file_info.cache_info().currsize == 0


class TestSortFiles:
    def test_sort_by_name(self, demo_tree):
        files = gather_entries(demo_tree)
        sorted_files = sort_files(files, "nom")
        names = [os.path.basename(f).lower() for f in sorted_files]
        assert names == sorted(names)

    def test_sort_by_size(self, demo_tree):
        files = gather_entries(demo_tree)
        sorted_files = sort_files(files, "taille")
        sizes = [file_info(f)[0] for f in sorted_files]
        assert sizes == sorted(sizes, reverse=True)

    def test_sort_by_date(self, demo_tree):
        files = gather_entries(demo_tree)
        sorted_files = sort_files(files, "date")
        mtimes = [file_info(f)[1] for f in sorted_files]
        assert mtimes == sorted(mtimes, reverse=True)

    def test_sort_empty(self):
        assert sort_files([], "nom") == []

    def test_sort_unknown_criterion_defaults_to_name(self, demo_tree):
        files = gather_entries(demo_tree)
        sorted_files = sort_files(files, "inconnu")
        names = [os.path.basename(f).lower() for f in sorted_files]
        assert names == sorted(names)


class TestBuildTree:
    def test_structure(self, demo_tree):
        files = gather_entries(demo_tree)
        entries = build_tree(demo_tree, files)
        dirs = [e for e in entries if e[2]]
        file_entries = [e for e in entries if not e[2]]
        assert len(dirs) == 3
        assert len(file_entries) == 6

    def test_depth_nonnegative(self, demo_tree):
        files = gather_entries(demo_tree)
        entries = build_tree(demo_tree, files)
        for depth, path, is_dir in entries:
            assert depth >= 0

    def test_deep_nesting(self, demo_tree):
        files = gather_entries(demo_tree)
        entries = build_tree(demo_tree, files)
        deep = [e for e in entries if "profond" in e[1]]
        assert len(deep) == 2
        assert deep[0][2] is True
        assert deep[1][0] == 2


class TestFilesUnderDir:
    def test_subdir(self, demo_tree):
        files = gather_entries(demo_tree)
        sub = os.path.join(demo_tree, "sous_dossier")
        result = files_under_dir(demo_tree, sub, files)
        assert len(result) == 2

    def test_root(self, demo_tree):
        files = gather_entries(demo_tree)
        result = files_under_dir(demo_tree, demo_tree, files)
        assert len(result) == 6

    def test_empty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            assert files_under_dir(tmp, tmp, []) == []


class TestDuplicates:
    def test_find_duplicates(self, demo_tree):
        import hashlib
        files = gather_entries(demo_tree)
        by_hash = {}
        for f in files:
            h = hashlib.md5(open(f, "rb").read()).hexdigest()
            by_hash.setdefault(h, []).append(f)
        dups = {h: p for h, p in by_hash.items() if len(p) > 1}
        assert len(dups) == 1
        assert len(list(dups.values())[0]) == 2

    def test_no_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(3):
                with open(os.path.join(tmp, f"f{i}.txt"), "w") as f:
                    f.write(f"unique-{i}")
            files = gather_entries(tmp)
            import hashlib
            by_hash = {}
            for f in files:
                h = hashlib.md5(open(f, "rb").read()).hexdigest()
                by_hash.setdefault(h, []).append(f)
            dups = {h: p for h, p in by_hash.items() if len(p) > 1}
            assert len(dups) == 0


class TestListPrinters:
    def test_returns_list(self):
        printers = list_printers()
        assert isinstance(printers, list)
        assert len(printers) >= 1

    def test_never_empty(self):
        printers = list_printers()
        assert printers != []


class TestPrintProfiles:
    def test_profiles_exist(self):
        assert "Standard" in PRINT_PROFILES
        assert "Recto-verso" in PRINT_PROFILES
        assert PRINT_PROFILES["Standard"] == {}

    def test_duplex_profile(self):
        assert PRINT_PROFILES["Recto-verso"].get("sides") == "two-sided-long-edge"

    def test_all_profiles_are_dicts(self):
        for name, opts in PRINT_PROFILES.items():
            assert isinstance(opts, dict), f"Profile {name} n'est pas un dict"


class TestSendToPrinter:
    def test_invalid_path_returns_error(self):
        success, err = send_to_printer("/nonexistent/file.txt")
        assert success is False
        assert isinstance(err, str)
        assert len(err) > 0

    def test_with_printer_name(self):
        success, err = send_to_printer("/nonexistent/file.txt", printer="nonexistent_printer")
        assert success is False

    def test_with_options(self):
        success, err = send_to_printer("/nonexistent/file.txt", options={"sides": "one-sided"})
        assert success is False


class TestExportToPdf:
    def test_nonexistent_input(self):
        with tempfile.TemporaryDirectory() as out:
            success, result = export_to_pdf("/nonexistent/input.txt", out)
            assert success is False
            assert isinstance(result, str)

    def test_output_dir_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "pdfs", "sub")
            src = os.path.join(tmp, "test.txt")
            with open(src, "w") as f:
                f.write("hello")
            export_to_pdf(src, out_dir)
            assert os.path.isdir(out_dir)
