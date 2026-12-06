"""Check the exact integration layout that Marketplace and HACS install."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import cast

from packaging.version import Version
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("custom_components/ssm")


def read(path: Path) -> dict[str, object]:
    """Decode and type-check the top-level JSON object."""
    with (ROOT / path).open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return cast("dict[str, object]", data)


def leaf_keys(data: dict[str, object], parent: str = "") -> Iterator[str]:
    """Flatten translation keys for synchronization checks."""
    for key, value in data.items():
        name = f"{parent}.{key}" if parent else key
        if isinstance(value, dict):
            yield from leaf_keys(value, name)
        elif isinstance(value, str) and value.strip():
            yield name
        else:
            raise ValueError(f"Expected nonempty translated text at {name}")


def check(test: bool, message: str) -> None:
    """Fail with a specific packaging error."""
    if not test:
        raise ValueError(message)


def validate(tag: str | None) -> None:
    """Validate metadata, tracked files, synchronized translations and images."""
    manifest = read(PACKAGE / "manifest.json")
    hacs = read(Path("hacs.json"))
    version = Version(str(manifest["version"]))
    check(manifest["domain"] == PACKAGE.name, "Manifest domain and directory differ.")
    check(
        hacs.get("zip_release") is False,
        "Release must install from the repository tree.",
    )
    check(
        hacs.get("content_in_root") is False,
        "Package must be in custom_components/ssm.",
    )
    check(not version.is_prerelease, "Release version should be stable.")
    if tag is not None:
        check(tag == f"v{version}", "Tag and manifest version differ.")
    check(
        Version(str(hacs["homeassistant"])) >= Version("2026.3.0"),
        "Home Assistant must support local brand files.",
    )
    paths = {
        Path(file)
        for file in subprocess.check_output(
            ("git", "ls-files", "-z", "--", str(PACKAGE)), cwd=ROOT, text=True
        ).split("\0")
        if file
    }
    required = {
        PACKAGE / name
        for name in (
            "manifest.json",
            "__init__.py",
            "api.py",
            "config.py",
            "config_flow.py",
            "const.py",
            "coordinator.py",
            "diagnostics.py",
            "sensor.py",
            "icons.json",
        )
    }
    check(required <= paths, f"Missing tracked runtime files: {required - paths}")
    for path in paths:
        check(
            path.suffix in {".json", ".png", ".py"} and not (ROOT / path).is_symlink(),
            f"Unexpected packaged file {path}",
        )
        if path.suffix == ".json":
            read(path)
    translations = PACKAGE / "translations"
    expected = set(leaf_keys(read(translations / "en.json")))
    for language in ("en", "sv", "hu"):
        path = translations / f"{language}.json"
        check(path in paths, f"Untracked translation {path}")
        actual = set(leaf_keys(read(path)))
        check(
            actual == expected,
            f"Translation keys differ in {language}: {actual ^ expected}",
        )
    for scale, suffix in ((1, ""), (2, "@2x")):
        for image_type in ("icon", "logo"):
            path = PACKAGE / "brand" / f"{image_type}{suffix}.png"
            check(path in paths, f"Untracked brand asset {path}")
            with Image.open(ROOT / path) as image:
                check(
                    image.format == "PNG" and image.mode == "RGBA",
                    f"Invalid PNG mode in {path}",
                )
                if image_type == "icon":
                    check(
                        image.size == (256 * scale, 256 * scale),
                        f"Invalid icon dimensions in {path}",
                    )
                else:
                    check(
                        128 * scale <= min(image.size) <= 256 * scale,
                        f"Invalid logo dimensions in {path}",
                    )
                image.verify()
    print(
        f"PASS package {version}, {len(paths)} runtime files, min HA {hacs['homeassistant']}"
    )


def main() -> None:
    """Validate the checked-out release tree."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tag", help="Verify that the proposed release tag matches the manifest."
    )
    validate(parser.parse_args().tag)


if __name__ == "__main__":
    main()
