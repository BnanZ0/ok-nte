from functools import wraps

import pyappify

_PATCH_INSTALLED = False


def install_package_update_patch():
    global _PATCH_INSTALLED
    if _PATCH_INSTALLED or not pyappify.is_package_install():
        return

    from pyappify import package_update

    original_sources = package_update._sources

    @wraps(original_sources)
    def sources_with_github(package, settings=None):
        sources = original_sources(package, settings)
        # Frozen 1.2.10 requires a single MirrorChyan source in the China ZIP manifest.
        if (
            package.get("app") == "ok-nte"
            and package.get("platform") == "win32"
            and package.get("profile") == "China"
            and len(sources) == 1
            and isinstance(package.get("update"), dict)
            and package["update"].get("sources") == sources
            and sources[0]["type"] == "mirrorchyan"
            and sources[0]["rid"] == "ok-nte-zip"
            and sources[0].get("channel", "stable") == "stable"
        ):
            sources.append({"type": "github", "repo": "BnanZ0/ok-nte"})
        return sources

    package_update._sources = sources_with_github
    _PATCH_INSTALLED = True
