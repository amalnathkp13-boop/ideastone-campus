"""Check ERP branding at http://localhost or the base URL passed on the command line."""

import base64
import json
import re
import sys
from pathlib import Path
from urllib.request import urlopen


root = Path(__file__).resolve().parents[3]
base_url = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost"
asset_prefix = "/ideastone_campus/static/src/img/"
images = root / "addons/ideastone_campus/static/src/img"
icons = images / "icons"
prefix = asset_prefix + "icons/"

with urlopen(base_url + "/web/login", timeout=10) as response:
    login = response.read().decode()
head = login.split("</head>", 1)[0]
assert "Sign in · Ideastone Campus ERP" in head
assert f'src="{asset_prefix}ideastone-logo.png"' in login

with urlopen(base_url + asset_prefix + "ideastone-logo.png", timeout=10) as response:
    assert response.read() == (images / "ideastone-logo.png").read_bytes()

for name in ("favicon.ico", "favicon-32x32.png", "favicon-16x16.png", "apple-touch-icon.png"):
    assert head.count(prefix + name) == 1, name

with urlopen(base_url + "/web/manifest.webmanifest", timeout=10) as response:
    manifest = json.load(response)

assert manifest["name"] == "Ideastone Campus ERP"
assert manifest["scope"] == "/web" and manifest["start_url"] == "/web"
assert len(manifest["icons"]) == 3
assert manifest["icons"][2]["purpose"] == "maskable"

for icon in manifest["icons"]:
    path = icon["src"]
    assert path.startswith(prefix), path
    with urlopen(base_url + path, timeout=10) as response:
        assert response.read() == (icons / path.removeprefix(prefix)).read_bytes(), path

with urlopen(base_url + "/web/offline", timeout=10) as response:
    offline_icon = re.search(rb"data:image/[^;]+;base64,([A-Za-z0-9+/=]+)", response.read())
assert offline_icon
assert base64.b64decode(offline_icon[1]) == (icons / "android-chrome-192x192.png").read_bytes()

print("Ideastone login logo, icon links, manifest, and served assets: OK")
