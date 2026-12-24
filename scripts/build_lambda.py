"""Build the Lambda package: only medroute/*.py, with fixed timestamps so that the same code gives the same file."""
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
out = root / "build" / "medroute.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted((root / "medroute").glob("*.py")):
        info = zipfile.ZipInfo(f"medroute/{f.name}", (2026, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        z.writestr(info, f.read_bytes())
print(f"{out.relative_to(root)}: {out.stat().st_size} bytes")
