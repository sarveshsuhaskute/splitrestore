"""Create .env with random local passwords. Existing values are never changed; missing ones are added."""
import secrets
from pathlib import Path

p = Path(__file__).resolve().parent.parent / ".env"
text = p.read_text() if p.exists() else ""
have = {line.split("=", 1)[0] for line in text.splitlines() if "=" in line}
wanted = {"POSTGRES_PASSWORD": secrets.token_hex(12), "RABBITMQ_PASSWORD": secrets.token_hex(12),
          "S3_SECRET": secrets.token_hex(12), "S3_KEY": "medroute", "BACKUP_KEY": secrets.token_hex(32)}
new = [f"{k}={v}\n" for k, v in wanted.items() if k not in have]
if new:
    p.write_text(text + "".join(new))
    p.chmod(0o600)
print(f"Added {len(new)} random local values to .env" if new else ".env is complete")
