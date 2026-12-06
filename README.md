# Directory Backup Utility

A local Python/Tkinter desktop application for creating compressed full-folder ZIP snapshots, verifying SHA-256 checksums, restoring to empty folders, retaining recent snapshots, and exporting an activity log.

## Requirements
Python 3.10+ with Tkinter. No pip dependencies. On some Linux distributions install `python3-tk` using the system package manager.

## Run
```bash
python directory_backup_utility.py
```

1. Select a source directory and a separate destination directory.
2. Choose how many snapshots to retain and click **Backup Now**.
3. Use **Verify ZIP** to check an archive's contents against the recorded SHA-256 checksums.
4. Use **Restore ZIP** and choose an empty directory. The restore refuses to overwrite existing files.
5. Optionally set an auto-backup interval in minutes. This works only while the application remains running.

## Notes and limitations
- Each ZIP is a **full snapshot**, not an incremental backup. Compression may reduce size but large folders may require substantial free space.
- Symlinks are skipped; the archive contains regular files only. File metadata and empty folders are not fully preserved.
- Files changing during backup may result in inconsistent snapshots. Stop writes to critical databases before backing them up.
- Retention removes older `backup_*.zip` archives from the selected destination. Use a dedicated backup directory.
- Restore validates path traversal and SHA-256 checksums, and does not overwrite files. Restoring into a fresh empty directory is recommended.
- Backups are **not encrypted**. Keep sensitive backups in a protected location.
- Configuration and history are stored in `~/.directory_backup_utility/`.
- Keep an independent backup on another drive or storage location. Test restoration regularly.

## GitHub
Suggested repository: `directory-backup-utility-python`
License: MIT (see LICENSE).
