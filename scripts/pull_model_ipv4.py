"""Reliable IPv4 model puller for Ollama with resumable HTTP range downloads.
Bypasses network drops and IPv6 routing failures.
"""

import hashlib
import json
from pathlib import Path
import socket
import time
import httpx

# Force entire Python process to use IPv4 only
_orig_getaddrinfo = socket.getaddrinfo


def _getaddrinfo_ipv4(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(
        host, port, socket.AF_INET, type, proto, flags
    )


socket.getaddrinfo = _getaddrinfo_ipv4


def download_blob_resumable(
    model: str,
    digest: str,
    target_path: Path,
    expected_size: int | None = None,
):
    if target_path.exists():
        hasher = hashlib.sha256()
        with open(target_path, "rb") as f:
            while chunk := f.read(1024 * 1024):
                hasher.update(chunk)
        if f"sha256:{hasher.hexdigest()}" == digest:
            print(f"[*] Blob {digest[:19]}... already valid.", flush=True)
            return

    url = f"https://registry.ollama.ai/v2/library/{model}/blobs/{digest}"
    temp_file = target_path.with_suffix(".part")

    max_retries = 15
    for attempt in range(1, max_retries + 1):
        try:
            bytes_done = temp_file.stat().st_size if temp_file.exists() else 0
            if expected_size and bytes_done >= expected_size:
                break

            headers = {}
            if bytes_done > 0:
                headers["Range"] = f"bytes={bytes_done}-"
                print(
                    f"[-] Resuming {digest[:19]}... from {bytes_done / (1024*1024):.1f} MB (attempt {attempt})",
                    flush=True,
                )
            else:
                print(
                    f"[-] Downloading {digest[:19]}... (attempt {attempt})",
                    flush=True,
                )

            with httpx.Client(timeout=30.0) as client:
                with client.stream(
                    "GET", url, headers=headers, follow_redirects=True
                ) as resp:
                    if resp.status_code == 416:  # Range not satisfiable -> done
                        break
                    if resp.status_code not in (200, 206):
                        resp.raise_for_status()

                    mode = (
                        "ab"
                        if resp.status_code == 206 and bytes_done > 0
                        else "wb"
                    )
                    with open(temp_file, mode) as f:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                            f.write(chunk)
                            bytes_done += len(chunk)
                            print(
                                f"\r    Downloaded {bytes_done / (1024*1024):.1f} MB",
                                end="",
                                flush=True,
                            )
            print()
            break
        except Exception as e:
            print(f"\n[!] Connection hiccup ({e}), retrying in 2s...", flush=True)
            time.sleep(2)

    # Verify integrity
    hasher = hashlib.sha256()
    with open(temp_file, "rb") as f:
        while chunk := f.read(1024 * 1024):
            hasher.update(chunk)
    computed = f"sha256:{hasher.hexdigest()}"
    if computed != digest:
        temp_file.unlink(missing_ok=True)
        raise ValueError(f"Digest mismatch! Expected {digest}, got {computed}")
    temp_file.replace(target_path)
    print(f"[+] Verified {digest[:19]}", flush=True)


def pull_model(model_name: str = "nomic-embed-text"):
    home = Path.home()
    ollama_dir = home / ".ollama" / "models"
    blobs_dir = ollama_dir / "blobs"
    manifest_dir = (
        ollama_dir / "manifests" / "registry.ollama.ai" / "library" / model_name
    )

    blobs_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)

    with httpx.Client(timeout=30.0) as client:
        manifest_url = (
            f"https://registry.ollama.ai/v2/library/{model_name}/manifests/latest"
        )
        print(f"[*] Fetching manifest for {model_name}...", flush=True)
        resp = client.get(
            manifest_url,
            headers={
                "Accept": "application/vnd.docker.distribution.manifest.v2+json"
            },
        )
        resp.raise_for_status()
        manifest_data = resp.json()

        manifest_file = manifest_dir / "latest"
        manifest_file.write_text(json.dumps(manifest_data), encoding="utf-8")
        print(f"[+] Manifest saved to {manifest_file}", flush=True)

        # Download config blob
        config_digest = manifest_data["config"]["digest"]
        cfg_path = blobs_dir / f"sha256-{config_digest.split(':')[1]}"
        download_blob_resumable(
            model_name,
            config_digest,
            cfg_path,
            manifest_data["config"].get("size"),
        )

        # Download layer blobs
        for layer in manifest_data["layers"]:
            layer_digest = layer["digest"]
            layer_path = blobs_dir / f"sha256-{layer_digest.split(':')[1]}"
            download_blob_resumable(
                model_name, layer_digest, layer_path, layer.get("size")
            )

    print(
        f"\n[SUCCESS] Model {model_name} successfully installed into Ollama!",
        flush=True,
    )


if __name__ == "__main__":
    pull_model("nomic-embed-text")
