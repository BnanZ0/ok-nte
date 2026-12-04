import json
import shutil
from errno import EXDEV
from filecmp import cmp
from pathlib import Path
from tempfile import TemporaryDirectory

from src.runtime.paths import USER_DATA_DIR

_COPIED_SOURCE_MARKER = ".ok-nte-copied-source"


def _prepare_legacy_midi(library_dir: Path, builtin_dir: Path) -> None:
    favorites_file = library_dir / ".favorites.json"
    if favorites_file.is_file():
        try:
            favorites = json.loads(favorites_file.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            favorites = None
        if isinstance(favorites, list):
            legacy_root = library_dir.resolve()
            migrated = []
            for entry in favorites:
                path = Path(str(entry))
                if path.is_relative_to(legacy_root):
                    entry = path.relative_to(legacy_root).as_posix()
                migrated.append(entry)
            if migrated != favorites:
                temporary = favorites_file.with_suffix(".json.tmp")
                temporary.write_text(
                    json.dumps(migrated, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                temporary.replace(favorites_file)

    public_dir = library_dir / "public"
    for path in builtin_dir.rglob("*"):
        previous = public_dir / path.relative_to(builtin_dir)
        if path.is_file() and previous.is_file() and cmp(previous, path, shallow=False):
            previous.unlink()
    if public_dir.is_dir() and not any(public_dir.iterdir()):
        public_dir.rmdir()


def _directory_id(source: Path) -> bytes:
    info = source.stat()
    return f"{info.st_dev}:{info.st_ino}".encode("ascii")


def _finish_cross_volume_move(source: Path, target: Path) -> None:
    try:
        shutil.rmtree(source)
        (target / _COPIED_SOURCE_MARKER).unlink(missing_ok=True)
    except OSError:
        # The new copy is ready. Keep the marker so cleanup can be retried at startup.
        pass


def _move_legacy_directory(source: Path, target: Path) -> None:
    try:
        source.rename(target)
        return
    except OSError as error:
        if error.errno != EXDEV:
            raise

    source_id = _directory_id(source)
    with TemporaryDirectory(dir=target.parent) as temporary:
        copy = Path(temporary) / target.name
        shutil.copytree(source, copy, symlinks=True)
        with (copy / _COPIED_SOURCE_MARKER).open("xb") as marker:
            marker.write(source_id)
        copy.rename(target)
    _finish_cross_volume_move(source, target)


def migrate_user_data() -> None:
    app_dir = USER_DATA_DIR.parent
    working_dir = Path.cwd()
    custom_chars = app_dir / "custom_chars"
    if not custom_chars.exists():
        custom_chars = working_dir / "custom_chars"

    sources = {
        custom_chars: "custom_chars",
        working_dir / "gift_configs": "gifts",
        USER_DATA_DIR / "gift_configs": "gifts",
        app_dir / "mid_lib": "mid_lib",
    }
    pending: dict[Path, tuple[Path, bool]] = {}
    for source, name in sources.items():
        target = USER_DATA_DIR / name
        if source == target or not source.exists():
            continue
        marker = target / _COPIED_SOURCE_MARKER
        copied = marker.is_file() and marker.read_bytes() == _directory_id(source)
        if target in pending or (target.exists() and not copied):
            raise FileExistsError(
                f"用户资料迁移冲突: 检测到多份可用于 user_data/{name}/ 的资料。"
                "请先备份并处理重复目录, 再重新启动。"
            )
        pending[target] = source, copied

    if pending:
        USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    for target, (source, copied) in pending.items():
        if copied:
            _finish_cross_volume_move(source, target)
            continue
        if target.name == "mid_lib":
            _prepare_legacy_midi(source, app_dir / "assets" / "midi")
        _move_legacy_directory(source, target)
