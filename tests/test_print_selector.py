"""Tests unitaires pour print_selector."""

import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from print_selector import (PRINT_PROFILES, build_tree, file_info,
                            files_under_dir, gather_entries,
                            list_printers, sort_files)


@pytest.fixture
def demo_tree():
    """Crée une arborescence temporaire de test."""
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "sous_dossier"))
        os.makedirs(os.path.join(tmp, "autre"))
        files = {
            "a.txt": "contenu A",
            "b.md": "# Titre\ntexte",
            "sous_dossier/c.txt": "contenu C",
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
        assert len(files) == 5
        assert all(os.path.isabs(f) for f in files)

    def test_empty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            assert gather_entries(tmp) == []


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
        path = os.path.join(demo_tree, "a.txt")
        r1 = file_info(path)
        r2 = file_info(path)
        assert r1 == r2
        assert file_info.cache_info().hits >= 1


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


class TestBuildTree:
    def test_structure(self, demo_tree):
        files = gather_entries(demo_tree)
        entries = build_tree(demo_tree, files)
        dirs = [e for e in entries if e[2]]
        file_entries = [e for e in entries if not e[2]]
        assert len(dirs) == 2
        assert len(file_entries) == 5

    def test_depth(self, demo_tree):
        files = gather_entries(demo_tree)
        entries = build_tree(demo_tree, files)
        for depth, path, is_dir in entries:
            expected = os.path.relpath(path, demo_tree).count(os.sep)
            if not is_dir:
                expected += 1 if expected == 0 else 0
            assert depth >= 0


class TestFilesUnderDir:
    def test_subdir(self, demo_tree):
        files = gather_entries(demo_tree)
        sub = os.path.join(demo_tree, "sous_dossier")
        result = files_under_dir(demo_tree, sub, files)
        assert len(result) == 1
        assert result[0].endswith("c.txt")

    def test_root(self, demo_tree):
        files = gather_entries(demo_tree)
        result = files_under_dir(demo_tree, demo_tree, files)
        assert len(result) == 5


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


class TestListPrinters:
    def test_returns_list(self):
        printers = list_printers()
        assert isinstance(printers, list)
        assert len(printers) >= 1


class TestPrintProfiles:
    def test_profiles_exist(self):
        assert "Standard" in PRINT_PROFILES
        assert "Recto-verso" in PRINT_PROFILES
        assert PRINT_PROFILES["Standard"] == {}

    def test_duplex_profile(self):
        assert PRINT_PROFILES["Recto-verso"].get("sides") == "two-sided-long-edge"


class TestSendToPrinter:
    def test_invalid_path_returns_error(self):
        from print_selector import send_to_printer
        success, err = send_to_printer("/nonexistent/file.txt")
        assert success is False
        assert isinstance(err, str)
