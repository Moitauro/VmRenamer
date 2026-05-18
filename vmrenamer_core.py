from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import shutil


APP_VERSION = "1.1.0"
LOG_FILE_NAME = "VmRenamer-operation.log"
VM_TEXT_EXTENSIONS = {".vmx", ".vmxf", ".vmdk"}


class VmRenamerError(Exception):
    """Base error for operation failures that should be shown to the user."""


@dataclass
class PlannedItem:
    kind: str
    src: Path
    dst: Path


@dataclass
class OperationResult:
    mode: str
    source: Path
    target: Path
    old_name: str
    new_name: str
    copied: list[Path] = field(default_factory=list)
    renamed: list[tuple[Path, Path]] = field(default_factory=list)
    updated_text: list[Path] = field(default_factory=list)
    skipped_text: list[Path] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    @property
    def changed_count(self) -> int:
        return len(self.copied) + len(self.renamed) + len(self.updated_text)


@dataclass
class CleanupSelection:
    delete_logs: bool = False
    delete_scoreboards: bool = False
    folders: list[str] = field(default_factory=list)


@dataclass
class CleanupResult:
    deleted_files: list[Path] = field(default_factory=list)
    deleted_folders: list[Path] = field(default_factory=list)
    deleted_folder_files: int = 0
    failures: list[str] = field(default_factory=list)


def normalize_mode(mode: str) -> str:
    if mode not in {"rename", "create"}:
        raise VmRenamerError(f"Unsupported mode: {mode}")
    return mode


def target_for(source: Path, new_name: str) -> Path:
    return source.parent / new_name


def transformed_relative_path(path: Path, root: Path, old_name: str, new_name: str) -> Path:
    rel = path.relative_to(root)
    parts = [part.replace(old_name, new_name) for part in rel.parts]
    return Path(*parts)


def _norm(path: Path) -> str:
    return str(path.resolve(strict=False)).casefold()


def build_plan(source: Path, new_name: str, mode: str) -> tuple[Path, list[PlannedItem]]:
    mode = normalize_mode(mode)
    source = source.resolve()
    if not source.exists() or not source.is_dir():
        raise VmRenamerError(f"Source folder does not exist: {source}")

    new_name = new_name.strip()
    if not new_name:
        raise VmRenamerError("New folder name cannot be empty.")

    old_name = source.name
    target = target_for(source, new_name)
    if target.exists():
        raise VmRenamerError(f"Target already exists: {target}")

    items: list[PlannedItem] = []
    final_paths: list[Path] = []
    if mode == "create":
        for path in source.rglob("*"):
            dst = target / transformed_relative_path(path, source, old_name, new_name)
            final_paths.append(dst)
            if path.is_dir():
                items.append(PlannedItem("dir", path, dst))
            elif path.is_file():
                items.append(PlannedItem("file", path, dst))
    else:
        moved_root = target
        children = [p for p in source.rglob("*")]
        for path in children:
            rel = transformed_relative_path(path, source, old_name, new_name)
            dst = moved_root / rel
            final_paths.append(dst)
            if path.name != dst.name or path.parent.relative_to(source) != dst.parent.relative_to(moved_root):
                items.append(PlannedItem("dir" if path.is_dir() else "file", moved_root / path.relative_to(source), dst))

        items.sort(key=lambda item: (item.kind != "file", -len(item.src.parts)))

    _validate_plan(items, target, final_paths)
    return target, items


def _validate_plan(items: list[PlannedItem], target: Path, final_paths: list[Path]) -> None:
    seen: dict[str, Path] = {}
    collisions: list[str] = []
    for path in final_paths:
        key = _norm(path)
        if key in seen:
            collisions.append(f"{path} conflicts with {seen[key]}")
        seen[key] = path

    if collisions:
        preview = "\n".join(collisions[:10])
        raise VmRenamerError(f"Rename/copy would create duplicate paths:\n{preview}")

    target_key = _norm(target)
    for item in items:
        if _norm(item.dst) == target_key:
            raise VmRenamerError(f"Invalid target path generated: {item.dst}")


def should_update_vm_text(path: Path, new_name: str) -> bool:
    return path.suffix.lower() in VM_TEXT_EXTENSIONS and path.stem == new_name


def update_vm_text_file(path: Path, old_name: str, new_name: str) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return False

    updated = text.replace(old_name, new_name)
    if updated == text:
        return True

    path.write_text(updated, encoding="utf-8")
    return True


def process_vm_folder(source: str | Path, new_name: str, mode: str, progress=None) -> OperationResult:
    source = Path(source).resolve()
    mode = normalize_mode(mode)
    old_name = source.name
    target, plan = build_plan(source, new_name, mode)
    result = OperationResult(mode=mode, source=source, target=target, old_name=old_name, new_name=new_name)

    total = max(len(plan), 1)
    if progress:
        progress(0, total, "Preparing")

    if mode == "rename":
        shutil.move(str(source), str(target))
        for index, item in enumerate(plan, start=1):
            if item.src == item.dst:
                continue
            dst = item.src.with_name(item.dst.name) if item.kind == "file" else item.dst
            item.src.rename(dst)
            result.renamed.append((item.src, dst))
            if item.kind == "file":
                _maybe_update_vm_text(dst, old_name, new_name, result)
            if progress:
                progress(index, total, dst.name)
    else:
        for index, item in enumerate(plan, start=1):
            if item.kind == "dir":
                item.dst.mkdir(parents=True, exist_ok=True)
            else:
                item.dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item.src, item.dst)
                result.copied.append(item.dst)
                _maybe_update_vm_text(item.dst, old_name, new_name, result)
            if progress:
                progress(index, total, item.dst.name)

    if progress:
        progress(total, total, "Done")
    return result


def _maybe_update_vm_text(path: Path, old_name: str, new_name: str, result: OperationResult) -> None:
    if not should_update_vm_text(path, new_name):
        return

    try:
        updated = update_vm_text_file(path, old_name, new_name)
    except OSError as exc:
        result.failures.append(f"Could not update {path}: {exc}")
        return

    if updated:
        result.updated_text.append(path)
    else:
        result.skipped_text.append(path)


def preview_cleanup(folder_path: str | Path, selection: CleanupSelection) -> tuple[list[Path], list[Path]]:
    folder = Path(folder_path)
    files: list[Path] = []
    folders: list[Path] = []

    if selection.delete_logs:
        files.extend(p for p in folder.rglob("*.log") if p.name != LOG_FILE_NAME)
    if selection.delete_scoreboards:
        files.extend(p for p in folder.rglob("*.scoreboard"))

    for name in selection.folders:
        candidate = folder / name
        if candidate.exists() and candidate.is_dir():
            folders.append(candidate)

    return sorted(set(files)), sorted(set(folders))


def cleanup_folder(folder_path: str | Path, selection: CleanupSelection) -> CleanupResult:
    files, folders = preview_cleanup(folder_path, selection)
    result = CleanupResult()

    for path in files:
        try:
            path.unlink()
            result.deleted_files.append(path)
        except OSError as exc:
            result.failures.append(f"Could not delete file {path}: {exc}")

    for path in folders:
        try:
            result.deleted_folder_files += sum(1 for child in path.rglob("*") if child.is_file())
            shutil.rmtree(path)
            result.deleted_folders.append(path)
        except OSError as exc:
            result.failures.append(f"Could not delete folder {path}: {exc}")

    return result


def write_operation_log(result: OperationResult, cleanup: CleanupResult | None = None) -> Path:
    log_path = result.target / LOG_FILE_NAME
    cleanup_file_count = 0
    if cleanup:
        cleanup_file_count = len(cleanup.deleted_files) + cleanup.deleted_folder_files

    final_copied = max(0, len(result.copied) - cleanup_file_count)
    lines = [
        f"VmRenamer {APP_VERSION}",
        f"Timestamp: {datetime.now().isoformat(timespec='seconds')}",
        f"Mode: {result.mode}",
        f"Source: {result.source}",
        f"Target: {result.target}",
        f"Old name: {result.old_name}",
        f"New name: {result.new_name}",
        "",
        f"Copied files after cleanup: {final_copied}",
        f"Copied files before cleanup: {len(result.copied)}",
        f"Renamed paths: {len(result.renamed)}",
        f"Updated VM text files: {len(result.updated_text)}",
        f"Skipped binary/non-UTF-8 VM files: {len(result.skipped_text)}",
    ]

    if result.failures:
        lines.append("")
        lines.append("Operation failures:")
        lines.extend(f"- {failure}" for failure in result.failures)

    if cleanup:
        lines.extend(
            [
                "",
                f"Deleted cleanup files: {len(cleanup.deleted_files)}",
                f"Deleted cleanup folders: {len(cleanup.deleted_folders)}",
                f"Files removed inside cleanup folders: {cleanup.deleted_folder_files}",
            ]
        )
        if cleanup.failures:
            lines.append("Cleanup failures:")
            lines.extend(f"- {failure}" for failure in cleanup.failures)

    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log_path
