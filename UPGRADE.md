# Updating an existing OpenWorld checkout

1. Close the current OpenWorld desktop app.
2. Make a backup of the existing repository folder.
3. Extract this package into the existing repository folder and overwrite matching files. Keep the existing `.git` folder; this package does not include or replace Git history.
4. Install the updated dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   python -m playwright install chromium
   ```

5. Start the app:

   ```powershell
   python main.py
   ```

6. Optional verification:

   ```powershell
   python -m unittest discover -s tests -v
   ```

The new database is created separately under `%LOCALAPPDATA%\OpenWorld\openworld.sqlite3`. Replacing repository source files will not overwrite that database. The older `state.json` updater marker is not used by this build; the version screen is informational and updates are manual.

## Version check HTTP 403 fix

This package also updates `backend.py` so the Version Information screen checks GitHub's commit Atom feed before trying the REST API. A successful check is cached under `%LOCALAPPDATA%\\OpenWorld\\version_check.json`. If GitHub is temporarily unavailable or rate-limited, OpenWorld shows the last successful result (when available) with a warning. This screen is informational; it does not automatically replace application files.

To apply only this fix to an already-installed 0.2.0 package, replace the existing root `backend.py` with the supplied `backend.py`, close OpenWorld, and restart it. Alternatively, merge the full ZIP as described above.
