"""Create a source archive using an explicit allowlist."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parent.parent
output = root / "dist" / "remindwell-source.zip"
output.parent.mkdir(exist_ok=True)
files = [root / name for name in ("README.md", "requirements.txt", ".env.example", ".gitignore", ".vercelignore", "app.py", "vercel.json")]
for folder, extensions in {
    "remindwell": {".py"}, "static": {".html", ".css", ".js", ".csv"},
    "tests": {".py"}, "docs": {".md"}, "understand": {".md"}, "scripts": {".py"},
}.items():
    files.extend(p for p in (root / folder).rglob("*") if p.is_file() and p.suffix in extensions and "__pycache__" not in p.parts
                 and p.name not in {"local_writer.py", "fetch_model.py"})
with ZipFile(output, "w", ZIP_DEFLATED) as archive:
    for file in sorted(files):
        archive.write(file, file.relative_to(root))
print(output)
