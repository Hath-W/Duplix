# Duplix

Duplix is a small desktop utility for finding duplicate files and safely moving
unneeded copies to the Recycle Bin. Files are matched by content, not by name.

## Features

- Scan one folder recursively for duplicates within it.
- Compare two non-overlapping folders for duplicates between them.
- Verify candidate files with SHA-256 after a fast size comparison.
- Preview text, PNG, and GIF content in the app, or open any file with its
	default application.
- Choose exactly which copies to keep or recycle.
- Scan in the background with progress reporting and cancellation.
- Skip symbolic links and report files that could not be read.

## Safety

- Duplix always keeps at least one file in every duplicate group.
- In comparison mode, folder A is protected. Suggested deletions come only from
	folder B. Use **Swap** before scanning to protect the other folder instead.
- A file's size, modification time, and filesystem identity are checked again
	immediately before recycling. Changed or replaced files are skipped.
- Selected files are sent to the operating system's Recycle Bin, not permanently
	deleted.

## Requirements

- Python 3.11 or newer with Tkinter
- Windows, macOS, or Linux with a supported desktop trash implementation

## Install and run

From PowerShell in this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m duplix
```

After installation, the `duplix` command also launches the app.

## Use

1. Select **One folder** or **Compare folders**.
2. Choose the folder or folders and start the scan.
3. Select a result to inspect its preview, path, size, date, and hash.
4. Change any **Keep** or **Delete** decisions in the results table.
5. Review the confirmation and move the selected copies to the Recycle Bin.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```