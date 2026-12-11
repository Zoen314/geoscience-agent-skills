"""Inspect the complete working tree, including untracked and ignored files."""

import os
import re
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {".git", "__pycache__", ".pytest_cache"}
IDENTIFIERS = (
    "wuz" + "q", "cor" + "yan", "han" + "hai", "us" + "tc",
    "z2687" + "790058", "C:\\" + "Users", "C:/" + "Users",
    "E:\\" + "Codex", "E:/" + "Codex", "D:\\" + "Codex", "D:/" + "Codex",
    "127.0.0.1:" + "7897", "127.0.0.1:" + "10808",
    "BEGIN " + "PRIVATE KEY", "ssh-" + "rsa", "Send" + "Key", "sci-" + "hub",
    "zhao" + "chenyang@", "x" + "shell", "college-" + "run", "hpc-" + "run",
    "Codex" + "Memory", "Obsidian" + "Vaults",
)
PATTERN = re.compile(b"|".join(re.escape(s.encode("ascii")) for s in IDENTIFIERS), re.I)
EXTENSIONS = {
    "." + suffix for suffix in (
        "pth", "pt2", "pt", "pb", "demff", "lammpstrj", "dump", "docx", "pptx",
        "sqlite", "db", "so", "o",
    )
}
FILENAMES = {"out" + "car", "xdat" + "car", "wave" + "car", "chg" + "car"}
TEXT_SUFFIXES = {".py", ".md", ".yaml", ".yml", ".json", ".txt", ".toml", ".cfg"}
TEXT_NAMES = {"LICENSE", ".gitignore"}


def scan(root: Path) -> tuple[int, list[str]]:
    scanned = 0
    issues = []

    def walk_error(exc: OSError) -> None:
        issues.append(f"{Path(exc.filename).relative_to(root)}: {exc.strerror}")

    for directory, dirs, files in os.walk(root, onerror=walk_error):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
        for name in [*dirs, *sorted(files)]:
            if name in EXCLUDED:
                continue
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if PATTERN.search(os.fsencode(name)):
                issues.append(f"{relative}: forbidden identifier in path")
            try:
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    issues.append(f"{relative}: linked entry cannot be audited in place")
                    if name in dirs:
                        dirs.remove(name)
                    continue
                if name in dirs:
                    continue
                scanned += 1
                if name.casefold() in FILENAMES or path.suffix.casefold() in EXTENSIONS:
                    issues.append(f"{relative}: forbidden artifact filename")
                if not stat.S_ISREG(info.st_mode):
                    issues.append(f"{relative}: expected a regular file")
                    continue
                check_encoding = path.suffix.lower() in TEXT_SUFFIXES or name in TEXT_NAMES
                with path.open("rb") as stream:
                    for number, line in enumerate(stream, 1):
                        for match in PATTERN.finditer(line):
                            token = match.group().decode("ascii")
                            issues.append(f"{relative}:{number}:{match.start() + 1}: forbidden {token!r}")
                        if check_encoding:
                            try:
                                decoded = line.decode("utf-8")
                            except UnicodeDecodeError as exc:
                                issues.append(f"{relative}:{number}:{exc.start + 1}: invalid UTF-8")
                                continue
                            if "\ufffd" in decoded or "\x00" in decoded:
                                issues.append(f"{relative}:{number}: invalid text character")
            except OSError as exc:
                issues.append(f"{relative}: {exc.strerror}")
    return scanned, issues


def main() -> int:
    count, issues = scan(ROOT)
    for issue in issues:
        print(issue)
    print(f"Privacy check: {count} files scanned, {len(issues)} violations.")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
