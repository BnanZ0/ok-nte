import json
import unittest
from contextlib import chdir
from errno import EXDEV
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.midi_player import library as midi_library
from src.runtime import user_data_migration


class TestUserDataMigration(unittest.TestCase):
    def test_migrates_legacy_data_and_keeps_user_and_builtin_midi_favorites(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            working_dir = root / "launch"
            data_dir = root / "user_data"
            legacy_library = root / "mid_lib"
            builtin_dir = root / "assets" / "midi"
            files = {
                root / "configs" / "ui_config.json": b"config",
                root / "custom_chars" / "external_chars" / "role.py": b"role",
                working_dir / "gift_configs" / "frames" / "gift.png": b"frame",
                legacy_library / "Music" / "mine.mid": b"user midi",
                legacy_library / "public" / "extra.mid": b"extra midi",
                legacy_library / "public" / "edited.mid": b"edited midi",
                legacy_library / "public" / "builtin.mid": b"builtin midi",
                builtin_dir / "builtin.mid": b"builtin midi",
                builtin_dir / "edited.mid": b"original midi",
            }
            for path, contents in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents)
            favorites_file = legacy_library / ".favorites.json"
            favorites_file.write_text(
                json.dumps(
                    [
                        (legacy_library / "Music" / "mine.mid").resolve().as_posix(),
                        (legacy_library / "public" / "builtin.mid").resolve().as_posix(),
                    ]
                ),
                encoding="utf-8",
            )

            with patch.object(user_data_migration, "USER_DATA_DIR", data_dir), chdir(working_dir):
                user_data_migration.migrate_user_data()
                user_data_migration.migrate_user_data()

            self.assertFalse(legacy_library.exists())
            self.assertFalse((working_dir / "gift_configs").exists())
            self.assertFalse((root / "custom_chars").exists())
            self.assertEqual((root / "configs" / "ui_config.json").read_bytes(), b"config")
            role_file = data_dir / "custom_chars/external_chars/role.py"
            self.assertEqual(role_file.read_bytes(), b"role")
            self.assertEqual((data_dir / "gifts/frames/gift.png").read_bytes(), b"frame")
            self.assertFalse((data_dir / "mid_lib/public/builtin.mid").exists())

            relocated = data_dir.rename(root / "relocated")
            with (
                patch.object(midi_library, "USER_DATA_DIR", relocated),
                patch.object(midi_library, "BUILTIN_MIDI_DIR", builtin_dir),
            ):
                library = midi_library.MidiLibraryService()
                library.index()
            songs = {song.id: song for song in library.list_songs()}
            self.assertEqual(
                {song_id for song_id, song in songs.items() if song.favorite},
                {"Music/mine.mid", "public/builtin.mid"},
            )
            self.assertEqual(songs["public/extra.mid"].path.read_bytes(), b"extra midi")
            self.assertEqual(songs["public/edited.mid"].path.read_bytes(), b"edited midi")

    def test_conflict_preserves_both_directories_before_any_move(self):
        for gift_directory in ("gifts", "gift_configs"):
            with self.subTest(gift_directory=gift_directory), TemporaryDirectory() as tmp:
                root = Path(tmp)
                data_dir = root / "user_data"
                (root / "custom_chars").mkdir()
                old_db = root / "gift_configs" / "db.json"
                new_db = data_dir / gift_directory / "db.json"
                for db, contents in ((old_db, b"old"), (new_db, b"new")):
                    db.parent.mkdir(parents=True)
                    db.write_bytes(contents)

                with (
                    patch.object(user_data_migration, "USER_DATA_DIR", data_dir),
                    chdir(root),
                    self.assertRaises(FileExistsError),
                ):
                    user_data_migration.migrate_user_data()

                self.assertTrue((root / "custom_chars").is_dir())
                self.assertEqual(old_db.read_bytes(), b"old")
                self.assertEqual(new_db.read_bytes(), b"new")

    def test_custom_chars_uses_working_directory_only_if_app_directory_is_missing(self):
        for app_has_chars in (True, False):
            with self.subTest(app_has_chars=app_has_chars), TemporaryDirectory() as tmp:
                root = Path(tmp)
                working_dir = root / "launch"
                data_dir = root / "user_data"
                working_db = working_dir / "custom_chars" / "db.json"
                working_db.parent.mkdir(parents=True)
                working_db.write_bytes(b"working")
                if app_has_chars:
                    app_db = root / "custom_chars" / "db.json"
                    app_db.parent.mkdir()
                    app_db.write_bytes(b"app")

                with (
                    patch.object(user_data_migration, "USER_DATA_DIR", data_dir),
                    chdir(working_dir),
                ):
                    user_data_migration.migrate_user_data()

                data = (data_dir / "custom_chars" / "db.json").read_bytes()
                self.assertEqual(data, b"app" if app_has_chars else b"working")
                self.assertEqual(working_db.exists(), app_has_chars)

    def test_renames_gift_data_already_under_user_data(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "user_data"
            old_db = data_dir / "gift_configs" / "db.json"
            old_db.parent.mkdir(parents=True)
            old_db.write_bytes(b"gift")

            with patch.object(user_data_migration, "USER_DATA_DIR", data_dir), chdir(data_dir):
                user_data_migration.migrate_user_data()

            self.assertFalse(old_db.parent.exists())
            self.assertEqual((data_dir / "gifts/db.json").read_bytes(), b"gift")

    def test_cross_volume_move_retries_copy_and_cleanup_without_overwriting_new_data(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            working_dir = root / "launch"
            data_dir = root / "user_data"
            source = working_dir / "gift_configs"
            target = data_dir / "gifts"
            (source / "frames").mkdir(parents=True)
            (source / "frames/gift.png").write_bytes(b"frame")
            (source / "db.json").write_bytes(b"gift")
            rename = Path.rename

            def rename_on_same_volume(path, destination):
                if path == source:
                    raise OSError(EXDEV, "cross-volume move")
                return rename(path, destination)

            def interrupt_copy(_source, destination, **_kwargs):
                destination.mkdir()
                raise OSError("copy interrupted")

            def interrupt_source_cleanup(path, *args, **kwargs):
                if path == source:
                    (path / "db.json").unlink()
                    raise PermissionError("source file is locked")
                return rmtree(path, *args, **kwargs)

            with (
                patch.object(user_data_migration, "USER_DATA_DIR", data_dir),
                chdir(working_dir),
                patch.object(Path, "rename", autospec=True, side_effect=rename_on_same_volume),
            ):
                with (
                    patch("shutil.copytree", side_effect=interrupt_copy),
                    self.assertRaises(OSError),
                ):
                    user_data_migration.migrate_user_data()
                self.assertFalse(target.exists())
                self.assertEqual((source / "db.json").read_bytes(), b"gift")

                with patch("shutil.rmtree", side_effect=interrupt_source_cleanup):
                    user_data_migration.migrate_user_data()
                self.assertTrue(source.exists())
                self.assertEqual((target / "db.json").read_bytes(), b"gift")
                self.assertEqual((target / "frames/gift.png").read_bytes(), b"frame")

                (target / "db.json").write_bytes(b"updated")
                user_data_migration.migrate_user_data()

            self.assertFalse(source.exists())
            self.assertEqual((target / "db.json").read_bytes(), b"updated")
            self.assertEqual({path.name for path in target.iterdir()}, {"db.json", "frames"})
