"""Make release zip: pack only what may be shared (the files the GitHub release will hold) into one zip file,
for sending PostHawk to someone or trying a fresh install. Double-click "Make release zip.bat".

What goes in is decided by .gitignore, exactly as for the release itself and as tests/test_release.py checks:
your data folder (settings, stream keys, character, scenes), logs (they include the first seconds of your
streams), avatars, models, the AI Python, FFmpeg and the outer wall's copy all stay out.

Before writing anything it checks every file that would go in, and makes no zip if it finds:
- one of your private values: each value in data/secrets.json (stream keys, API keys) is looked for in every
  file. Only the file's name is shown, never the value;
- a path into someone's own Windows user folder (C:\\Users\\<name>\\...);
- a model or a Live2D file (.gguf, .onnx, .moc3 and the like), or any file over 50 MB.

The zip is written next to the PostHawk folder (not inside it), named PostHawk-<version>-<date>.zip, with
everything inside a folder named PostHawk. Nothing in the PostHawk folder is changed.

    python tools/make_release_zip.py

Standard library only.
"""
import fnmatch
import json
import re
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE2D_FILES = (".moc3", ".model3.json", ".exp3.json", ".motion3.json", ".physics3.json", ".cdi3.json",
                ".pose3.json", ".userdata3.json", ".vtube.json", ".cmo3", ".can3")
MODEL_FILES = (".gguf", ".onnx", ".safetensors", ".pt", ".pth", ".ckpt")
BIGGEST = 50 * 1024 * 1024
PERSONAL_PATH = re.compile(rb"(?i)c:[\\/]+users[\\/]+(?![\\/]|you\b|<)")     # C:\Users\<someone>, not C:\Users\You
SHORTEST_SECRET = 8                                                    # shorter values could match by chance


def release_files(root=ROOT):
    """Every file that would be shared: everything except what root/.gitignore keeps out. Folder names are
    matched whatever their capitals, as Windows (and git on Windows) does: an "FFmpeg" folder is "ffmpeg/"."""
    root = Path(root)
    rules = [line.strip() for line in (root / ".gitignore").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.strip().startswith("#")]
    folders = {r.rstrip("/").lower() for r in rules if r.endswith("/")} | {".git"}
    patterns = [r for r in rules if not r.endswith("/")]
    for p in sorted(root.rglob("*")):
        if not p.is_file() or folders & {part.lower() for part in p.relative_to(root).parts}:
            continue
        if any(fnmatch.fnmatch(p.name, pattern) for pattern in patterns):
            continue
        yield p


def kept_out(root=ROOT):
    """The folders in PostHawk that stay out (for telling the user)."""
    root = Path(root)
    rules = [line.strip() for line in (root / ".gitignore").read_text(encoding="utf-8").splitlines()
             if line.strip().endswith("/") and not line.strip().startswith("#")]
    names = {r.rstrip("/").lower() for r in rules}
    return sorted(p.name for p in root.iterdir() if p.is_dir() and p.name.lower() in names)


def secret_values(root=ROOT):
    """The private values in data/secrets.json (never shown: only used to look for them)."""
    try:
        data = json.loads((Path(root) / "data" / "secrets.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = []

    def walk(value):
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str) and len(value.strip()) >= SHORTEST_SECRET:
            found.append(value.strip().encode("utf-8"))
    walk(data)
    return found


def problems(root=ROOT, files=None):
    """What would make the zip unsafe to share: [(file, why)]. Never includes a private value itself."""
    root = Path(root)
    files = list(release_files(root)) if files is None else files
    secrets = secret_values(root)
    found = []
    for p in files:
        name = p.relative_to(root).as_posix()
        lower = p.name.lower()
        if lower.endswith(LIVE2D_FILES) or lower.endswith(MODEL_FILES):
            found.append((name, "a model or Live2D file: those are never shared"))
            continue
        size = p.stat().st_size
        if size > BIGGEST:
            found.append((name, f"{size / 1024 ** 2:,.0f} MB: far bigger than anything of PostHawk's own"))
            continue
        try:
            data = p.read_bytes()
        except OSError as e:
            found.append((name, f"it could not be read ({e})"))
            continue
        if any(secret in data for secret in secrets):
            found.append((name, "it holds one of your private values from data/secrets.json (a stream key or "
                                "an API key)"))
        if PERSONAL_PATH.search(data):
            found.append((name, "it mentions a folder inside someone's own Windows user folder (C:\\Users\\<name>)"))
    return found


def version(root=ROOT):
    text = (Path(root) / "posthawk" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', text, re.M)
    return m.group(1) if m else "0"


def target(root=ROOT, out_dir=None, today=None):
    out_dir = Path(out_dir) if out_dir else Path(root).resolve().parent
    stem = f"PostHawk-{version(root)}-{today or time.strftime('%Y-%m-%d')}"
    path, n = out_dir / f"{stem}.zip", 2
    while path.exists():
        path, n = out_dir / f"{stem}-{n}.zip", n + 1
    return path


def make(root=ROOT, out_dir=None, out=print, today=None):
    """Make the zip. Returns its path, or None (with the reasons said) if it would not be safe."""
    root = Path(root)
    files = list(release_files(root))
    out(f"PostHawk {version(root)}: {len(files)} files to share, "
        f"{sum(p.stat().st_size for p in files) / 1024 ** 2:,.1f} MB before packing.")
    left = kept_out(root)
    if left:
        out("Kept out (yours, or other people's software): " + ", ".join(left) + ".")
    out("Checking every file for your private values, personal folder paths, models and Live2D files...")
    found = problems(root, files)
    if found:
        out("")
        out("NO zip was made. These files should not be shared as they are:")
        for name, why in found:
            out(f"  {name}: {why}")
        out("Remove the private part from each, or move the file out of the PostHawk folder, then run this again.")
        return None
    path = target(root, out_dir, today)
    partial = path.with_name(path.name + ".part")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in files:
                z.write(p, "PostHawk/" + p.relative_to(root).as_posix())
        partial.replace(path)
    except OSError as e:
        partial.unlink(missing_ok=True)
        out(f"The zip could not be written ({e}).")
        return None
    out("")
    out(f"Made: {path} ({path.stat().st_size / 1024 ** 2:,.1f} MB).")
    out("It holds only PostHawk's own files: unzip it anywhere and follow INSTALL.md inside to set it up from scratch.")
    return path


def main(argv):
    return 0 if make() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
