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
