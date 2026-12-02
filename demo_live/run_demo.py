"""Start the 5 demo services, send realistic traffic, save real traces to traces.jsonl."""
import random, shutil, subprocess, sys, time
from pathlib import Path

import requests
from ports import PORTS

HERE = Path(__file__).parent
OUT = HERE / "out"
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir()

procs = []
try:
    for name in PORTS:
        log = open(OUT / f"{name}.log", "w")
        procs.append(subprocess.Popen([sys.executable, "shop.py", name], cwd=HERE,
                                      stdout=log, stderr=log))
    for name, port in PORTS.items():
        for _ in range(60):
            try:
                requests.get(f"http://127.0.0.1:{port}/health", timeout=1)
                break
            except requests.RequestException:
                time.sleep(0.5)
        else:
            sys.exit(f"{name} did not start. See demo_live/out/{name}.log")
    print("All 5 services are up. Sending traffic...")
    rng = random.Random(1)
    for i in range(120):
        n = rng.randint(1, 20)
        requests.get(f"http://127.0.0.1:{PORTS['frontend']}/checkout/{n}", timeout=5)
        if i % 2 == 0:
            requests.get(f"http://127.0.0.1:{PORTS['billing']}/invoices/{n}", timeout=5)
        if i % 3 == 0:
            requests.get(f"http://127.0.0.1:{PORTS['loyalty']}/points/{n}", timeout=5)
    time.sleep(1)
finally:
    for p in procs:
        p.terminate()

with open(HERE / "traces.jsonl", "w") as dst:
    for f in sorted(OUT.glob("*.jsonl")):
        dst.write(f.read_text())
print("Saved real traces to demo_live/traces.jsonl")
