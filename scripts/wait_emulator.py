"""Wait until the AWS emulator answers."""
import sys
import time
import urllib.request

for _ in range(240):
    try:
        urllib.request.urlopen("http://localhost:47566/_floci/health", timeout=2)
        sys.exit(0)
    except OSError:
        time.sleep(0.25)
sys.exit("The emulator did not start: see `docker compose logs floci`")
