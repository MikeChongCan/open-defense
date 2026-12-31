# Blood daemon load proof

The receiver reads synthetic JSON event metadata over one Unix socket. It checks
the sequence, keeps the most recent 256 records, and acknowledges each record
after it stores it. The input line limit is 512 bytes. This measures the Blood
event loop and in-memory retention. The product daemon's SQLite writer and
session management are outside this test.

The driver sends one event every 100 ms on a monotonic schedule. It waits for
the exact sequence and byte count before sending the next event. A missed
acknowledgment, a delay over one second, an early exit, or a final count mismatch
fails the run. The driver sends 3,000 warm-up events in five minutes and
864,000 measured events in 24 hours. The driver samples
the receiver's RSS with macOS `ps` once per minute, starting at the midpoint
of the first minute of each measurement hour. Each hour must have 60 samples.
The mean in the last hour must be at most 120% of the mean in the first hour.

Record the Mac model, OS, compiler, workload and limits before starting.
Use a fresh run directory for each run. Keep run data in the ignored
`.scratch/` directory. The real run uses `caffeinate -i` to prevent idle
sleep for its lifetime.

## Commands

Run from the repository root with the workspace's pinned Blood on PATH.

```sh
mkdir -p .scratch/soak-proof
cp tests/proof/soak/{main,package}.blood .scratch/soak-proof/
(cd .scratch/soak-proof && blood check && blood lint && blood build od_soak.main -o receiver)
python3 tests/proof/soak/drive.py .scratch/soak-proof/receiver .scratch/soak-proof/quick quick
python3 tests/proof/soak/drive.py .scratch/soak-proof/receiver .scratch/soak-proof/negative gap
python3 tests/proof/soak/drive.py .scratch/soak-proof/receiver .scratch/soak-proof/oversize oversize
nohup caffeinate -i python3 tests/proof/soak/drive.py .scratch/soak-proof/receiver .scratch/soak-proof/real real </dev/null >.scratch/soak-proof/real.log 2>&1 &
```

The two negative invocations must exit nonzero. `setup.json` is written
before the receiver starts. `rss.csv` holds the samples and acknowledgment
counts. `pids.json` lists both processes. `result.json` is written when the run
stops. Only a real run with `status: pass` proves the
24-hour check.
