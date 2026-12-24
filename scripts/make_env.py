"""Create .env with random local passwords. The file is ignored by git and never overwritten."""
import secrets
from pathlib import Path

p = Path(__file__).resolve().parent.parent / ".env"
if p.exists():
    print(".env already exists")
else:
    names = ["POSTGRES_PASSWORD", "RABBITMQ_PASSWORD", "S3_SECRET"]
    p.write_text("".join(f"{n}={secrets.token_hex(12)}\n" for n in names) + "S3_KEY=medroute\n")
    p.chmod(0o600)
    print("Created .env with random local passwords")
