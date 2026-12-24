"""Build the zip files for the Claude app: python dist/build.py

Only morning-digest is packed. The other skills need hooks or local settings files,
which the app does not have.
"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ["morning-digest"]


def files(skill):
    folder = ROOT / "skills" / skill
    return {path.relative_to(folder.parent).as_posix(): path.read_bytes().replace(b"\r\n", b"\n")
            for path in sorted(folder.rglob("*")) if path.is_file() and "__pycache__" not in path.parts}


if __name__ == "__main__":
    for skill in SKILLS:
        with zipfile.ZipFile(ROOT / "dist" / (skill + ".zip"), "w", zipfile.ZIP_DEFLATED) as archive:
            for name, content in files(skill).items():
                archive.writestr(zipfile.ZipInfo(name, (2026, 12, 24, 0, 0, 0)), content)
        print("dist/%s.zip" % skill)
