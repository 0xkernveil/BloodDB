"""Package the verified WASM and local UI as one offline HTML file."""
from base64 import b64encode
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = root / "examples/playground"
build = root / "build"
html = (src / "index.html").read_text()
for token, value in {
    "/* CSS */": (src / "style.css").read_text(),
    "/* VOLUME */": (root / "bindings/wasm/volume.mjs").read_text(),
    "/* APP */": (src / "app.mjs").read_text(),
    "WASM_BASE64": b64encode((build / "blooddb.wasm").read_bytes()).decode(),
}.items():
    assert html.count(token) == 1
    html = html.replace(token, value)
(build / "playground.html").write_text(html)
