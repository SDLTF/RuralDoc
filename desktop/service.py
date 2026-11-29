"""Frozen service entry point. Readiness contains no credentials or patient data."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import threading

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore")
    args = parser.parse_args()
    from ruraldoc.desktop_store import profile_db, restore_backup
    profile = os.environ.get("RURALDOC_PROFILE", "practice")
    os.environ["RURALDOC_PLUS_DB"] = str(profile_db(profile))
    os.environ["RURALDOC_DESKTOP"] = "1"
    if args.restore:
        try:
            print(json.dumps(restore_backup(Path(args.restore), profile)), flush=True)
        except Exception as exc:
            print(json.dumps({"error": str(exc)}), flush=True)
            sys.exit(2)
        return
    if len(os.environ.get("RURALDOC_DESKTOP_TOKEN", "")) < 32:
        sys.exit("Desktop authentication token required")
    import uvicorn
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    os.environ["RURALDOC_ORIGIN"] = f"http://127.0.0.1:{port}"
    from app.workbench_server import app
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False, timeout_graceful_shutdown=3))

    def parent_pipe():
        # EOF also shuts down after a shell crash; no orphan clinical service.
        sys.stdin.readline()
        server.should_exit = True
    threading.Thread(target=parent_pipe, daemon=True).start()
    print(json.dumps({"port": port}), flush=True)
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
