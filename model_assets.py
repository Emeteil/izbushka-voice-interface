import hashlib
import os
from pathlib import Path
import platform
import tarfile
import uuid

import requests


OLLAMA_VERSION = "0.40.15"
OLLAMA_HASHES = {
    "amd64": "628c018404a4206493efd38e46251c154ede5141b8b8dc85c659b3b027c47379",
    "arm64": "7f699ead5cdb4ae1ed89b888b148a238af188708800871e1889ab9dcee95f247",
}


def install_ollama(root):
    if platform.system() == "Windows":
        from windows_assets import install_ollama as install_windows_ollama
        return install_windows_ollama(root)
    if platform.system() != "Linux":
        raise RuntimeError("managed_ollama_requires_linux")
    arch = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64"}.get(platform.machine())
    if arch not in OLLAMA_HASHES:
        raise RuntimeError("managed_ollama_unsupported_arch")
    target = Path(root) / ("ollama-" + OLLAMA_VERSION + "-" + arch)
    binary = target / "bin" / "ollama"
    if (target / ".complete").exists() and binary.exists():
        return str(binary)
    staging = target.with_name(target.name + ".staging-" + uuid.uuid4().hex)
    staging.mkdir(parents=True)
    archive = staging / "download.part"
    digest = hashlib.sha256()
    url = "https://github.com/ollama/ollama/releases/download/v{}/ollama-linux-{}.tar.zst".format(
        OLLAMA_VERSION, arch)
    with requests.get(url, stream=True, timeout=(15, 30)) as response:
        response.raise_for_status()
        with archive.open("wb") as output:
            for chunk in response.iter_content(1024 * 1024):
                digest.update(chunk)
                output.write(chunk)
    if digest.hexdigest() != OLLAMA_HASHES[arch]:
        raise RuntimeError("ollama_checksum_mismatch")
    import zstandard
    with archive.open("rb") as source:
        with zstandard.ZstdDecompressor().stream_reader(source) as stream:
            with tarfile.open(fileobj=stream, mode="r|") as tar:
                tar.extractall(staging, filter="data")
    archive.unlink()
    if not (staging / "bin" / "ollama").is_file():
        raise RuntimeError("ollama_binary_missing")
    (staging / ".complete").write_text(OLLAMA_VERSION)
    if target.exists():
        if (target / ".complete").exists() and binary.exists():
            return str(binary)
        os.replace(target, target.with_name(target.name + ".broken-" + uuid.uuid4().hex))
    os.replace(staging, target)
    return str(binary)
