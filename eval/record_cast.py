"""Record a command's terminal output as an asciicast v2 file (the format asciinema plays), with real timing.

    python eval/record_cast.py runs/demo.cast -- python eval/harness.py --version 0.5 --csv ... --run-dir ...

Used for the demo: the video's terminal part is rendered from this file, so what it shows is what the run printed,
when it printed it. Keys and DSNs are not echoed: the command line is written to the header as given, so pass
secrets through the environment, never as arguments.
"""
import json, os, pty, select, subprocess, sys, time


def main():
    out, cmd = sys.argv[1], sys.argv[sys.argv.index("--") + 1:]
    width, height = int(os.environ.get("CAST_COLS", "118")), int(os.environ.get("CAST_ROWS", "34"))
    master, slave = pty.openpty()
    import fcntl, struct, termios
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
    env = dict(os.environ, COLUMNS=str(width), LINES=str(height), PYTHONUNBUFFERED="1", TERM="xterm-256color")
    t0 = time.time()
    p = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, env=env, close_fds=True)
    os.close(slave)
    with open(out, "w") as f:
        f.write(json.dumps({"version": 2, "width": width, "height": height, "timestamp": int(t0),
                            "title": " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd))}) + "\n")
        while True:
            r, _, _ = select.select([master], [], [], 0.5)
            if r:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    data = b""
                if not data:
                    break
                text = data.decode("utf-8", "replace")
                f.write(json.dumps([round(time.time() - t0, 3), "o", text]) + "\n")
                f.flush()
                sys.stdout.write(text)
                sys.stdout.flush()
            elif p.poll() is not None:
                break
    p.wait()
    sys.exit(p.returncode)


if __name__ == "__main__":
    main()
