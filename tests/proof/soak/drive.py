"""Drive the Blood receiver and measure its resident memory."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import statistics
import subprocess
import time


ACK_TIMEOUT = 1.0
RSS_LIMIT_PERCENT = 120
REAL = (10, 300, 86400, 3600, 60)
QUICK = (100, 1, 4, 2, 0.5)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def command(*args):
    return subprocess.check_output(args, text=True, timeout=3).strip()


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def sleep_until(target):
    time.sleep(max(0, target - time.monotonic()))


def acknowledge(replies, expected):
    reply = replies.readline(64)
    if reply != expected:
        raise RuntimeError(f"expected {expected!r}, received {reply!r}")


def run(receiver, folder, mode, setup, result):
    rate, warmup, duration, window, sample_period = setup["workload"]
    count = rate * (warmup + duration)
    samples = []
    client, server = socket.socketpair()
    with client, server, (folder / "receiver.log").open("wb") as log:
        with subprocess.Popen(
            [str(receiver.resolve())], stdin=server, stdout=server, stderr=log, env={}
        ) as daemon:
            server.close()
            write_json(folder / "pids.json", {"driver": setup["driver_pid"], "receiver": daemon.pid})
            try:
                with client.makefile("rb") as replies, (folder / "rss.csv").open("w") as rss:
                    writer = csv.writer(rss)
                    writer.writerow(["measurement_seconds", "rss_kib", "acknowledged"])
                    start = time.monotonic()
                    wall_start = time.time()
                    sample_at = warmup + sample_period / 2
                    for sequence in range(1, count + 1):
                        target = start + (sequence - 1) / rate
                        sleep_until(target)
                        left = target + ACK_TIMEOUT - time.monotonic()
                        if left <= 0:
                            raise RuntimeError(f"missed send deadline for event {sequence}")
                        event = {
                            "sequence": sequence + (mode == "gap" and sequence == 2),
                            "session": f"session-{sequence % 4}",
                            "destination": "model.example.invalid",
                            "method": "POST",
                            "path": "/v1/messages" + ("x" * 600 if mode == "oversize" else ""),
                            "bytes": sequence % 65536,
                            "decision": "allow",
                            "source": "enforced",
                        }
                        client.settimeout(left)
                        client.sendall((json.dumps(event, separators=(",", ":")) + "\n").encode())
                        left = target + ACK_TIMEOUT - time.monotonic()
                        if left <= 0:
                            raise RuntimeError(f"missed acknowledgment deadline for event {sequence}")
                        client.settimeout(left)
                        acknowledge(replies, f"{sequence} {event['bytes']}\n".encode())
                        if time.monotonic() > target + ACK_TIMEOUT:
                            raise RuntimeError(f"late acknowledgment for event {sequence}")
                        result["acknowledged"] = sequence
                        wall_elapsed = time.time() - wall_start
                        elapsed = time.monotonic() - start
                        if abs(wall_elapsed - elapsed) > ACK_TIMEOUT:
                            raise RuntimeError("wall and monotonic clocks disagreed by over one second")
                        if elapsed >= sample_at:
                            value = int(command("/bin/ps", "-o", "rss=", "-p", str(daemon.pid)))
                            sampled = time.monotonic() - start
                            if value <= 0 or sampled >= sample_at + sample_period / 2:
                                raise RuntimeError("invalid or late RSS sample")
                            samples.append((sampled - warmup, value))
                            writer.writerow([f"{sampled - warmup:.6f}", value, sequence])
                            rss.flush()
                            sample_at += sample_period
                    sleep_until(start + warmup + duration)
                    client.settimeout(ACK_TIMEOUT)
                    client.shutdown(socket.SHUT_WR)
                    acknowledge(replies, f"done {count}\n".encode())
                    if daemon.wait(timeout=ACK_TIMEOUT) != 0 or replies.read(1):
                        raise RuntimeError("receiver failed to exit cleanly")
            finally:
                if daemon.poll() is None:
                    daemon.kill()
                    daemon.wait()
                result["receiver_exit_code"] = daemon.returncode
    first = [value for elapsed, value in samples if 0 <= elapsed < window]
    last = [value for elapsed, value in samples if duration - window <= elapsed < duration]
    required = int(window / sample_period)
    result.update(first_samples=len(first), last_samples=len(last), rss_samples=len(samples))
    if len(first) != required or len(last) != required or len(samples) != int(duration / sample_period):
        raise RuntimeError("incomplete RSS sample windows")
    result.update(first_mean_kib=statistics.mean(first), last_mean_kib=statistics.mean(last))
    if 100 * sum(last) > RSS_LIMIT_PERCENT * sum(first):
        raise RuntimeError("last window mean RSS exceeded 120% of the first")


def interrupted(signum, _frame):
    raise RuntimeError(f"interrupted by signal {signum}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receiver", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("mode", choices=("real", "quick", "gap", "oversize"))
    args = parser.parse_args()
    args.folder.mkdir()
    setup = {
        "mode": args.mode,
        "started_utc": utc_now(),
        "driver_pid": os.getpid(),
        "model": command("/usr/sbin/sysctl", "-n", "hw.model"),
        "macos": command("/usr/bin/sw_vers", "-productVersion"),
        "macos_build": command("/usr/bin/sw_vers", "-buildVersion"),
        "architecture": command("/usr/bin/uname", "-m"),
        "receiver_sha256": hashlib.sha256(args.receiver.read_bytes()).hexdigest(),
        "compiler": "Blood 0.0.28 (workspace pin)",
        "workload_units": ["events/second", "warmup seconds", "measurement seconds",
                           "RSS window seconds", "RSS sample period seconds"],
        "workload": REAL if args.mode == "real" else QUICK,
        "ack_deadline_seconds": ACK_TIMEOUT,
        "last_to_first_mean_rss_limit_percent": RSS_LIMIT_PERCENT,
    }
    write_json(args.folder / "setup.json", setup)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    result = {"status": "fail", "acknowledged": 0}
    try:
        run(args.receiver, args.folder, args.mode, setup, result)
        result["status"] = "pass"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
    finally:
        result["finished_utc"] = utc_now()
        write_json(args.folder / "result.json", result)
    print(json.dumps(result))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
