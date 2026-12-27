"""Package BloodDB Studio and the WASM engine as one offline page and a Pages artifact."""
from base64 import b64encode
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "examples/playground"
BUILD = ROOT / "build"


def page():
    html = (SRC / "index.html").read_text(encoding="utf-8")
    module = (BUILD / "blooddb.wasm").read_bytes()
    if not module.startswith(b"\0asm\x01\0\0\0"):
        raise ValueError("Expected a WebAssembly 1 binary. Run make wasm.")
    for token, value in {
        "/* CSS */": "\n".join((SRC / name).read_text(encoding="utf-8")
                                for name in ("style.css", "guide.css")),
        "/* VOLUME */": (ROOT / "bindings/wasm/volume.mjs").read_text(encoding="utf-8"),
        "/* SCENARIOS */": (SRC / "scenarios.mjs").read_text(encoding="utf-8"),
        "/* GUIDE */": (SRC / "guide.mjs").read_text(encoding="utf-8"),
        "/* STUDIO */": (SRC / "studio.mjs").read_text(encoding="utf-8"),
        "/* APP */": (SRC / "app.mjs").read_text(encoding="utf-8"),
        "WASM_BASE64": b64encode(module).decode("ascii"),
    }.items():
        if html.count(token) != 1:
            raise ValueError(f"Missing or duplicate placeholder {token}")
        if "</script" in value.lower() or "</style" in value.lower():
            raise ValueError(f"Unsafe embedded content for {token}")
        html = html.replace(token, value)
    return html.encode("utf-8")


if __name__ == "__main__":
    data = page()
    for path in (BUILD / "playground.html", ROOT / "site/index.html", ROOT / "docs/playground/index.html"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"Wrote {path.relative_to(ROOT)} ({len(data):,} bytes)")
