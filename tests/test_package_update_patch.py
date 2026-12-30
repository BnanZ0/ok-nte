import hashlib
import json
import logging
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pyappify
from pyappify import package_apply, package_update

from src.patches import package_update_patch

MIRROR = {
    "type": "mirrorchyan",
    "rid": "ok-nte-zip",
    "channel": "stable",
    "os": "win",
    "arch": "x64",
}
GITHUB = {"type": "github", "repo": "BnanZ0/ok-nte"}
INDEX = "ok-nte-win32-China-update.json"


class TestPackageUpdatePatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.app = self.root / "data/apps/ok-nte"
        self.app.mkdir(parents=True)
        self.manifest = self.app / "pyappify-package.json"
        self.package = {
            "format": 1,
            "app": "ok-nte",
            "platform": "win32",
            "profile": "China",
            "version": "v1.7.0",
            "index_name": INDEX,
            "update": {"sources": [MIRROR]},
        }
        self.manifest.write_text(json.dumps(self.package), encoding="utf-8")
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "PYAPPIFY_PACKAGE_DIR": str(self.app),
                    "PYAPPIFY_MIRRORCHYAN_CDK": "",
                },
            )
        )
        self.enterContext(patch.object(package_update_patch, "_PATCH_INSTALLED", False))
        self.enterContext(patch.object(package_update, "_sources", package_update._sources))

    def test_non_package_install_and_repeated_startup(self):
        original = package_update._sources
        with patch.object(pyappify, "is_package_install", return_value=False):
            package_update_patch.install_package_update_patch()
        self.assertIs(package_update._sources, original)
        package_update_patch.install_package_update_patch()
        installed = package_update._sources
        package_update_patch.install_package_update_patch()
        self.assertIs(package_update._sources, installed)
        self.assertEqual(package_update._sources(self.package), [MIRROR, GITHUB])
        self.assertEqual(self.package["update"]["sources"], [MIRROR])

    def test_china_checks_the_windows_x64_channel_before_github(self):
        package_update_patch.install_package_update_patch()
        with patch.object(package_update, "_open") as request:
            request.return_value.__enter__.return_value.read.return_value = (
                b'{"code":0,"data":{"version_name":"v1.7.1"}}'
            )
            self.assertEqual(package_update.get_version_list()[0]["version"], "v1.7.1")
        request.assert_called_once()
        url = urlsplit(request.call_args.args[0])
        self.assertEqual(url.path, "/api/resources/ok-nte-zip/latest")
        query = parse_qs(url.query)
        self.assertEqual(query["os"], ["win"])
        self.assertEqual(query["arch"], ["x64"])
        self.assertEqual(query["channel"], ["stable"])
        self.assertNotIn("cdk", query)

    def test_other_packages_and_existing_sources_are_unchanged(self):
        original = package_update._sources
        package_update_patch.install_package_update_patch()
        settings = {"mirrorchyan_rid": "ok-nte-zip"}
        no_sources = self.package | {"update": {}}
        self.assertEqual(
            package_update._sources(no_sources, settings), original(no_sources, settings)
        )
        for overrides in (
            {"app": "other"},
            {"profile": "Global"},
            {"platform": "linux"},
            {"update": {"sources": [dict(MIRROR, rid="other")]}},
            {"update": {"sources": [dict(MIRROR, channel="beta")]}},
            {"update": {"sources": [MIRROR, GITHUB]}},
            {"update": {"sources": [GITHUB]}},
        ):
            with self.subTest(overrides=overrides):
                package = self.package | overrides
                self.assertEqual(package_update._sources(package), original(package))

    def test_github_selection_survives_full_and_incremental_updates(self):
        package_update_patch.install_package_update_patch()
        before = self.manifest.read_bytes()
        self.assertEqual(pyappify.get_update_sources()["selected"], "mirrorchyan")
        pyappify.set_update_source("github")
        self.assertEqual(self.manifest.read_bytes(), before)

        for version in ("v1.7.1", "v1.7.2"):
            data = version.encode()
            record = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            rel = "working/main.py"
            new = self.package | {"version": version, "files": {rel: record}}
            archive = self.root / f"{version}.zip"
            with ZipFile(archive, "w") as z:
                prefix = "ok-nte/data/apps/ok-nte/"
                z.writestr(prefix + "pyappify-package.json", json.dumps(new))
                z.writestr(prefix + rel, data)
                if version == "v1.7.2":
                    z.writestr("changes.json", json.dumps({"modified": [prefix + rel]}))
            package_apply.apply_package(str(self.app), archive, logging.getLogger(__name__))
            self.assertEqual(json.loads(self.manifest.read_bytes()), new)
            state = pyappify.get_update_sources()
            self.assertEqual(state["sources"], ["mirrorchyan", "github"])
            self.assertEqual(state["selected"], "github")

        version = "v1.7.3"
        filename = f"ok-nte-win32-China-full-{version}.zip"
        releases = [{"tag_name": version, "assets": [{"name": INDEX}]}]
        index = {"version": version, "full": {"file": filename}}
        with patch.object(package_update, "_get_json", side_effect=[releases, index]) as get:
            self.assertEqual(package_update.get_version_list()[0]["version"], version)
            plan, _ = package_update._package_plan(str(self.app), new, version, 5)
        base = f"https://github.com/BnanZ0/ok-nte/releases/download/{version}/"
        self.assertEqual(get.call_args.args[0], base + INDEX)
        self.assertEqual([item[2] for item in plan], ["ranged", "full"])
        self.assertTrue(all(item[0] == base + filename for item in plan))
        self.assertEqual(pyappify.set_update_source("mirrorchyan")["selected"], "mirrorchyan")
