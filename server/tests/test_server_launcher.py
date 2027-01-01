import subprocess
from pathlib import Path


def test_server_launcher_cli_is_reachable_from_project_root():
    root = Path(__file__).resolve().parents[2]
    launcher = root / "server" / "run_python.js"
    assert launcher.is_file()

    result = subprocess.run(
        ["node", str(launcher), "-m", "server.main", "--help"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "serve" in result.stdout


def test_project_python_launcher_runs_modules_in_the_virtualenv():
    root = Path(__file__).resolve().parents[2]
    launcher = root / "server" / "run_python.js"
    assert launcher.is_file()

    result = subprocess.run(
        ["node", str(launcher), "-m", "pytest", "--version"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "pytest" in result.stdout.lower()


def test_zenith_launcher_replaces_existing_detached_backend(tmp_path):
    import json
    import os
    import signal
    import socket
    import time
    import urllib.request

    root = Path(__file__).resolve().parents[2]
    zenith_script = root / "scripts" / "start_zenith.js"
    assert zenith_script.is_file()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    zenith_home = tmp_path / "zenith-home"
    env_json = json.dumps(
        {
            "ZENITH_HOME": str(zenith_home),
            "ZENITH_HOST": "127.0.0.1",
            "ZENITH_PORT": str(port),
        }
    )

    node_code = (
        f"const z = require({json.dumps(str(zenith_script))});"
        f"(async () => {{"
        f"  const cfg = z.resolveBackendConfig({env_json});"
        f"  const stopped = await z.stopExistingBackend(cfg);"
        f"  const pid = await z.startDetachedBackend(cfg, Object.assign({{}}, process.env, {env_json}), 20000);"
        f"  console.log(JSON.stringify({{ stopped, pid, pidFile: cfg.pidFile, healthUrl: cfg.healthUrl }}));"
        f"}})().catch((e) => {{ console.error(e); process.exit(1); }});"
    )

    first = subprocess.run(
        ["node", "-e", node_code],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    first_info = json.loads(first.stdout.strip().splitlines()[-1])
    first_pid = first_info["pid"]
    assert first_info["stopped"] == []

    second = None
    second_pid = None
    try:
        with urllib.request.urlopen(first_info["healthUrl"], timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["status"] == "ok"
            assert body["handler"] is True

        second = subprocess.run(
            ["node", "-e", node_code],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert second.returncode == 0, second.stderr
        second_info = json.loads(second.stdout.strip().splitlines()[-1])
        second_pid = second_info["pid"]

        assert first_pid in second_info["stopped"]
        assert second_pid != first_pid

        # Old backend must be terminated
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                os.kill(first_pid, 0)
                time.sleep(0.05)
            except ProcessLookupError:
                break
        else:
            raise AssertionError(f"Old backend PID {first_pid} is still alive")

        # New detached backend must be healthy
        with urllib.request.urlopen(second_info["healthUrl"], timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["status"] == "ok"
            assert body["handler"] is True
    finally:
        for pid in (first_pid, second_pid):
            if pid:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass


def test_zenith_launcher_closes_untracked_backend_on_port(tmp_path):
    import json
    import os
    import signal
    import socket
    import sys
    import time
    import urllib.request

    root = Path(__file__).resolve().parents[2]
    zenith_script = root / "scripts" / "start_zenith.js"

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    zenith_home = tmp_path / "zenith-home"
    env = dict(os.environ)
    env["ZENITH_HOME"] = str(zenith_home)
    env["ZENITH_HOST"] = "127.0.0.1"
    env["ZENITH_PORT"] = str(port)

    untracked = subprocess.Popen(
        [sys.executable, "-m", "server.main", "serve"],
        cwd=root,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    new_pid = None
    try:
        health_url = f"http://127.0.0.1:{port}/health"
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(health_url, timeout=1) as resp:
                    if resp.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError("Untracked backend did not become healthy")

        env_json = json.dumps(
            {
                "ZENITH_HOME": str(zenith_home),
                "ZENITH_HOST": "127.0.0.1",
                "ZENITH_PORT": str(port),
            }
        )
        node_code = (
            f"const z = require({json.dumps(str(zenith_script))});"
            f"(async () => {{"
            f"  const cfg = z.resolveBackendConfig({env_json});"
            f"  const stopped = await z.stopExistingBackend(cfg);"
            f"  const pid = await z.startDetachedBackend(cfg, Object.assign({{}}, process.env, {env_json}), 20000);"
            f"  console.log(JSON.stringify({{ stopped, pid }}));"
            f"}})().catch((e) => {{ console.error(e); process.exit(1); }});"
        )
        res = subprocess.run(
            ["node", "-e", node_code],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        info = json.loads(res.stdout.strip().splitlines()[-1])
        new_pid = info["pid"]
        assert untracked.pid in info["stopped"]
        assert new_pid != untracked.pid
        assert untracked.wait(timeout=3) is not None

        with urllib.request.urlopen(health_url, timeout=5) as resp:
            assert resp.status == 200
    finally:
        if untracked.poll() is None:
            untracked.terminate()
        if new_pid:
            try:
                os.kill(new_pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


