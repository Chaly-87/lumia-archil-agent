"""storage.py — storage + exec backends for ReconAgent.

Two backends behind one small interface:

- LocalStore:  a local directory. Used for dry-run / tests / CI. Exec runs
  via subprocess in that directory.
- ArchilStore: an Archil disk. Files go through the object API
  (put_object / get_object) and exec runs serverless on Archil with the
  disk mounted at /mnt/archil (cwd = disk root), so the reconciliation
  compute happens next to the data and its outputs persist on the disk.

Interface: put(key, data) / get(key) -> bytes / exists(key) /
append(key, text) / exec(cmd) -> (exit_code, stdout, stderr) / describe()
"""

import os
import subprocess
from pathlib import Path


class LocalStore:
    """Dry-run backend: a plain directory that mimics an Archil disk."""

    def __init__(self, root=".local-disk"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def describe(self) -> str:
        return f"local directory {self.root} (dry-run)"

    def _path(self, key: str) -> Path:
        return self.root / key

    def put(self, key: str, data) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            p.write_text(data, encoding="utf-8")
        else:
            p.write_bytes(data)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def append(self, key: str, text: str) -> None:
        current = self.get(key).decode("utf-8") if self.exists(key) else ""
        self.put(key, current + text)

    def exec(self, cmd: str):
        proc = subprocess.run(cmd, shell=True, cwd=self.root,
                              capture_output=True, text=True, timeout=300)
        return proc.returncode, proc.stdout, proc.stderr


class ArchilStore:
    """Live backend: an Archil disk via the official Python SDK.

    Credentials come from ARCHIL_API_KEY / ARCHIL_REGION environment
    variables (see https://docs.archil.com). The disk is created on first
    use and reused afterwards, so reports and the audit log persist
    between agent runs.
    """

    def __init__(self, disk_name="lumia-recon-agent", region=None):
        import archil  # imported lazily so dry-run needs no SDK install

        self._archil = archil
        self.region = region or os.environ.get("ARCHIL_REGION", "aws-us-east-1")
        archil.configure(api_key=os.environ["ARCHIL_API_KEY"], region=self.region)
        self.disk = self._get_or_create(disk_name)
        self.disk_name = disk_name

    def _get_or_create(self, name: str):
        for d in self._archil.list_disks():
            if getattr(d, "name", None) == name:
                return self._archil.get_disk(d.id)
        return self._archil.create_disk(name=name).disk

    def describe(self) -> str:
        return f"Archil disk '{self.disk_name}' (region {self.region})"

    def put(self, key: str, data) -> None:
        self.disk.put_object(key, data)

    def get(self, key: str) -> bytes:
        return self.disk.get_object(key)

    def exists(self, key: str) -> bool:
        try:
            self.disk.get_object(key)
            return True
        except Exception:
            return False

    def append(self, key: str, text: str) -> None:
        current = self.get(key).decode("utf-8") if self.exists(key) else ""
        self.put(key, current + text)

    def exec(self, cmd: str):
        """Run a command serverless on Archil with the disk mounted.

        Uses a python:3.13 base image so `python3` is guaranteed. Falls
        back to the default exec image if the custom image is rejected.
        """
        try:
            result = self.disk.exec(cmd, base_image="python:3.13")
        except TypeError:
            result = self.disk.exec(cmd)
        except Exception:
            result = self.disk.exec(cmd)
        stdout = getattr(result, "stdout", "") or ""
        stderr = getattr(result, "stderr", "") or ""
        exit_code = getattr(result, "exit_code", 0)
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        return int(exit_code), stdout, stderr


def get_store(dry_run: bool = False, local_root: str = ".local-disk"):
    """Return the right backend. Dry-run is forced when no API key is set."""
    if dry_run or not os.environ.get("ARCHIL_API_KEY"):
        return LocalStore(local_root)
    return ArchilStore()


class ArchilRestStore:
    """Live backend over the Archil Control Plane REST API (stdlib only).

    Same contract as ArchilStore, but talks HTTPS directly to the
    region's control-plane host instead of the SDK. File transfer goes
    through serverless exec with base64 payloads (the S3 object API is
    served from a different host). Auth: bearer API key from
    ARCHIL_API_KEY, or an injected `api_fn(method, path, body)` ->
    (status, json) callable for vault-managed credentials.

    Endpoints (docs.archil.com/api-reference):
      GET  /api/disks                 list disks
      POST /api/disks                 create disk {name}
      POST /api/disks/{id}/exec       {command, baseImage}
    """

    HOSTS = {
        "aws-us-east-1": "control.green.us-east-1.aws.prod.archil.com",
        "aws-eu-west-1": "control.green.eu-west-1.aws.prod.archil.com",
        "aws-us-west-2": "control.green.us-west-2.aws.prod.archil.com",
        "gcp-us-central1": "control.blue.us-central1.gcp.prod.archil.com",
    }

    def __init__(self, disk_name="lumia-recon-agent", region=None, api_fn=None):
        self.region = region or os.environ.get("ARCHIL_REGION", "aws-us-east-1")
        self.disk_name = disk_name
        self._api_fn = api_fn or self._env_api
        self.disk_id = self._get_or_create(disk_name)

    def _env_api(self, method, path, body=None):
        import json as _json
        import urllib.request

        req = urllib.request.Request(
            f"https://{self.HOSTS[self.region]}{path}",
            data=_json.dumps(body).encode() if body is not None else None,
            method=method,
        )
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {os.environ['ARCHIL_API_KEY']}")
        with urllib.request.urlopen(req, timeout=330) as resp:
            return resp.status, _json.loads(resp.read().decode())

    def _call(self, method, path, body=None):
        status, payload = self._api_fn(method, path, body)
        if not isinstance(payload, dict) or not payload.get("success"):
            err = payload.get("error") if isinstance(payload, dict) else payload
            raise RuntimeError(f"Archil API HTTP {status}: {err}")
        return payload.get("data")

    def _get_or_create(self, name):
        for d in self._call("GET", "/api/disks") or []:
            if isinstance(d, dict) and d.get("name") == name:
                return d.get("id") or d.get("diskId")
        data = self._call("POST", "/api/disks", {"name": name})
        return data["diskId"]

    def describe(self) -> str:
        return f"Archil disk '{self.disk_name}' ({self.disk_id}, region {self.region}, REST)"

    def exec(self, cmd: str):
        data = self._call("POST", f"/api/disks/{self.disk_id}/exec",
                          {"command": cmd, "baseImage": "python:3.13"})
        return int(data.get("exitCode", 0)), data.get("stdout", ""), data.get("stderr", "")

    def put(self, key: str, data) -> None:
        import base64

        raw = data.encode() if isinstance(data, str) else bytes(data)
        enc = base64.b64encode(raw).decode()
        chunks = [enc[i:i + 6000] for i in range(0, len(enc), 6000)] or [""]
        parent = str(Path(key).parent)
        code, _, err = self.exec(
            f"mkdir -p {parent!r} && printf %s {chunks[0]!r} | base64 -d > {key!r}")
        if code != 0:
            raise RuntimeError(f"put {key} failed: {err}")
        for chunk in chunks[1:]:
            code, _, err = self.exec(f"printf %s {chunk!r} | base64 -d >> {key!r}")
            if code != 0:
                raise RuntimeError(f"put {key} (append) failed: {err}")

    def get(self, key: str) -> bytes:
        import base64

        code, out, err = self.exec(f"base64 -w0 {key!r}")
        if code != 0:
            raise RuntimeError(f"get {key} failed: {err}")
        return base64.b64decode(out.strip())

    def exists(self, key: str) -> bool:
        code, out, _ = self.exec(f"test -f {key!r} && echo yes || echo no")
        return code == 0 and out.strip() == "yes"

    def append(self, key: str, text: str) -> None:
        current = self.get(key).decode("utf-8") if self.exists(key) else ""
        self.put(key, current + text)
