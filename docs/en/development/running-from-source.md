# Running from Source

## Environment Setup

- Python 3.12.
- [uv](https://docs.astral.sh/uv/) is recommended.
- A Windows development environment.

```bash
git clone https://github.com/BnanZ0/ok-nte.git
cd ok-nte
uv sync
```

## Starting the Application

```bash
# Production entry point
python main.py

# Debug entry point with more detailed logs
python main_debug.py
```

## Tests and Static Checks

The repository uses `unittest`. When a local virtual environment is available, prefer its interpreter:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "*.py" --top-level-directory .
.\.venv\Scripts\python.exe -m py_compile src\flow.py
```

If Ruff is installed, you can run:

```powershell
ruff check .
```

## Building the Documentation Site

Documentation dependencies are separate from application dependencies. After installation, you can generate HTML that can be hosted by any static web server:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-docs.txt
.\.venv\Scripts\python.exe -m mkdocs build --strict
```

The default output directory is `site/`. To preview the site locally:

```powershell
.\.venv\Scripts\python.exe -m mkdocs serve
```

## Background operation (experimental)

Both options under **Settings → Background operation (experimental)** are off by default.

- **Background input** uses window messages without moving, locking or restoring the system pointer. Some clicks and relative camera movements may fail. The game can still move the pointer.
- **Pseudo-minimize** makes the background game window transparent and click-through during one-time tasks. Use WGC and windowed mode with matching privileges. Leave the game restored and switch to another window. Pause, finish the task or disable this option to restore visibility.

With both options enabled, the hidden window moves temporarily to align click targets with the pointer. Continuous pointer movement may delay or interrupt clicks. Try a non-combat task first.
If the app crashes while the game is transparent, run `python pseudo_minimize.py --restore` with matching privileges.
Setting `OK_NTE_BACKGROUND_INPUT=1` forces background input on until the variable is unset and the app is restarted.
