# VmRenamer

VmRenamer is a small Windows Tkinter utility for renaming or cloning VMware VM folders.

## Features

- Rename an existing VM folder or create a copied folder with a new name.
- Rename files and nested folders that contain the old VM name.
- Update UTF-8 VM descriptor/config text in matching `.vmx`, `.vmxf`, and descriptor `.vmdk` files.
- Preflight target collisions before changing files.
- Optional cleanup for `.log`, `.scoreboard`, and selected subfolders.
- Operation log written to `VmRenamer-operation.log` in the processed folder.

## Run From Source

```powershell
python VmRenamer.py
```

## Test

```powershell
python -m unittest discover -s tests
```

## Build

```powershell
pyinstaller VmRenamer.spec
```
