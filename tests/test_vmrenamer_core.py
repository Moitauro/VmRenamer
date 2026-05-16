import tempfile
import unittest
from pathlib import Path

from vmrenamer_core import (
    CleanupSelection,
    VmRenamerError,
    build_plan,
    cleanup_folder,
    process_vm_folder,
)


class VmRenamerCoreTests(unittest.TestCase):
    def test_create_mode_copies_and_updates_vm_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "OldVM"
            root.mkdir()
            (root / "OldVM.vmx").write_text('displayName = "OldVM"', encoding="utf-8")
            (root / "OldVM.log").write_text("log", encoding="utf-8")

            result = process_vm_folder(root, "NewVM", "create")

            self.assertTrue((Path(tmp) / "NewVM" / "NewVM.vmx").exists())
            self.assertTrue((Path(tmp) / "OldVM" / "OldVM.vmx").exists())
            self.assertEqual((Path(tmp) / "NewVM" / "NewVM.vmx").read_text(encoding="utf-8"), 'displayName = "NewVM"')
            self.assertEqual(len(result.copied), 2)
            self.assertEqual(len(result.updated_text), 1)

    def test_rename_mode_renames_subfolders_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "OldVM"
            nested = root / "OldVM-cache"
            nested.mkdir(parents=True)
            (nested / "OldVM.vmx").write_text("OldVM", encoding="utf-8")

            result = process_vm_folder(root, "NewVM", "rename")

            self.assertFalse(root.exists())
            self.assertTrue((Path(tmp) / "NewVM" / "NewVM-cache" / "NewVM.vmx").exists())
            self.assertEqual(result.target.name, "NewVM")

    def test_preflight_rejects_existing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "OldVM"
            root.mkdir()
            (Path(tmp) / "NewVM").mkdir()

            with self.assertRaises(VmRenamerError):
                build_plan(root, "NewVM", "create")

    def test_preflight_rejects_internal_name_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "OldVM"
            root.mkdir()
            (root / "OldVM.vmx").write_text("old", encoding="utf-8")
            (root / "NewVM.vmx").write_text("new", encoding="utf-8")

            with self.assertRaises(VmRenamerError):
                build_plan(root, "NewVM", "rename")

    def test_cleanup_reports_files_and_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.log").write_text("log", encoding="utf-8")
            (root / "a.scoreboard").write_text("score", encoding="utf-8")
            folder = root / "cache"
            folder.mkdir()

            result = cleanup_folder(
                root,
                CleanupSelection(delete_logs=True, delete_scoreboards=True, folders=["cache"]),
            )

            self.assertEqual(len(result.deleted_files), 2)
            self.assertEqual(len(result.deleted_folders), 1)
            self.assertFalse((root / "a.log").exists())
            self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
