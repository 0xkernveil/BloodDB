"""Stage B. Run on macOS with Blood 0.0.19 on PATH, in a disposable directory."""
from pathlib import Path
import fcntl
import json
import re
import statistics
import subprocess as sp
import tempfile
import time

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / "tests/fixtures"
FAILURES = {
    "C06": ("type Offset = u64 where self < 4096\npub fn bad(i: u64) -> Offset { i }", "type_mismatch"),
    "C07": ('pub fn bad() -> bool { std.sys.Fs.exists("x") ?? false }', "service_wiring|missing_provider|missing_effect"),
    "C21": ("pub fn bad() -> u64 { let t = Tx { n: 1 }; let x = finish(move t); x + t.n }", "use_after_move"),
    "C22": ("pub fn bad() { let t = Tx { n: 1 } }", "linear_not_consumed"),
    "C22-early": ("pub fn bad(stop: bool) fails { std.NotFound } { let t = Tx { n: 1 }; if stop { fail std.NotFound {} }; let _ = finish(move t) }", "linear_not_consumed"),
    "C23": ("struct Snapshot { n: u64 }\npub fn bad(s: Snapshot) { s.n = 3 }", "cannot_mutate_immutable_borrow"),
    "C24": ("pub fn bad() -> [u8] { let b = std.bytes.Bytes.new(); b.resize(4096, 0); b.view_of() }", "view_escapes"),
    "C25": ("priv fn at(p: [u8; 4096], i: u64) -> u8 requires i < 4096 { p[i] }\npub fn bad(p: [u8; 4096]) -> u8 { at(p, 4096) }", "contract_violation_static"),
}
HEADER = """namespace probe
linear struct Tx { n: u64 }
priv fn finish(move t: Tx) -> u64 { let Tx { n } = move t; n }
"""


def negative_tests(tmp):
    (tmp / "package.blood").write_text('Package { name: "probe", src: "src" }\n')
    (tmp / "src").mkdir()
    src = tmp / "src/main.blood"
    src.write_text(HEADER + "pub fn ok() -> u64 { finish(Tx { n: 1 }) }\n")
    sp.run(["blood", "check"], cwd=tmp, check=True)
    failed = []
    for name, (case, expected) in FAILURES.items():
        src.write_text(HEADER + case + "\n")
        p = sp.run(["blood", "check"], capture_output=True, text=True, cwd=tmp)
        msg = p.stdout + p.stderr
        print(name, msg.splitlines()[0])
        if not p.returncode or not re.search(expected, msg.splitlines()[0]):
            failed.append(name)
    assert not failed, failed


def checks(tmp):
    exe = tmp / "probes"
    sp.run(["blood", "--version"], check=True)
    sp.run(["blood", "test"], cwd=HERE, check=True)
    sp.run(["blood", "build", "-o", str(exe)], cwd=HERE, check=True)
    sp.run(["otool", "-L", str(exe)], check=True)
    print("exe_bytes", exe.stat().st_size)
    starts = []
    for _ in range(21):
        t = time.perf_counter_ns()
        sp.run([exe], cwd=tmp, check=True)
        starts.append(time.perf_counter_ns() - t)
    print("first_ns", starts[0], "median_warm_ns", statistics.median(starts[1:]))
    p = sp.run([exe, "echo"], input=b"hello", cwd=tmp, capture_output=True)
    assert (p.returncode, p.stdout, p.stderr) == (7, b"hello", b"stderr\n")

    def measure(mode):
        p = sp.run(["/usr/bin/time", "-l", exe, *([mode] if mode else [])], cwd=tmp, check=True, capture_output=True, text=True)
        rss = int(re.search(r"(\d+)  maximum resident set size", p.stderr)[1])
        print(mode or "empty", "rss_bytes", rss, p.stdout.strip())

    measure("file")
    with (tmp / "moved").open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = sp.run([exe, "lock"], cwd=tmp, capture_output=True, timeout=3)
        assert busy.returncode == 1 and json.loads(busy.stderr)
    sp.run([exe, "lock"], cwd=tmp, check=True)
    print("lock contention and release ok")
    with (tmp / "rows").open("wb") as out:
        for i in range(100000):
            out.write(f"{i:08d}".encode() + b"." * 492)
    for mode in ["", "maps", "scan", "vectors", "hash", "borrow"]:
        measure(mode)
    for fixture in ("edge_cases", "corrupt_inputs"):
        lines = (FIXTURES / (fixture + ".jsonl")).read_bytes().splitlines()
        accepted = [i + 1 for i, line in enumerate(lines) if valid(exe, line)]
        print("cursor accepts", fixture, accepted)
        if fixture == "edge_cases":
            assert len(accepted) == len(lines)
    print("cursor accepts extras", [k for k, v in {
        "duplicate": b'{"a":1,"a":2}', "nan": b'{"x":NaN}', "overflow": b'{"x":1e400}',
        "surrogate": br'{"x":"\ud800"}', "depth65": b'{"x":' + b"["*64 + b"]"*64 + b"}",
        "badUTF8": b'{"a":"\xff"}', "trailing": b'{}{}'
    }.items() if valid(exe, v)])
    negative_tests(tmp)


def valid(exe, data):
    return sp.run([exe, "json"], input=data, capture_output=True, check=True).stdout == b"true\n"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        checks(Path(d))
