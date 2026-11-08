import hashlib
import json
import os
from pathlib import Path
from urllib.request import urlopen


MODEL_TAG = "qwen3.5:2b-q4_K_M"
MODEL_HASH = "20cb277f0967ace47b0b5d5658e5e494a88937f7378b74b5a266496400938f4c"
PROJECTOR_HASH = "5ddf560e34046fd958b2576324f2a9b57d70f297afe6526958d60a23f3bfc20b"
MANIFEST = {
    "schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
    "config": {"mediaType": "application/vnd.docker.container.image.v1+json",
               "digest": "sha256:37f57288e2ab61515e0db050eb9eee2d4b25881e49d95e7d20b2809b245d6220", "size": 177},
    "layers": [
        {"mediaType": "application/vnd.ollama.image.projector", "digest": "sha256:" + PROJECTOR_HASH,
         "size": 671372768, "from": "mmproj.gguf"},
        {"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + MODEL_HASH,
         "size": 1274396992, "from": "model.gguf"},
        {"mediaType": "application/vnd.ollama.image.template",
         "digest": "sha256:b507b9c2f6ca642bffcd06665ea7c91f235fd32daeefdf875a0f938db05fb315", "size": 13},
        {"mediaType": "application/vnd.ollama.image.license",
         "digest": "sha256:50cbab8a892c5f2993b8c7351a99182507472def3b1374558308605d99b86b32", "size": 11343},
        {"mediaType": "application/vnd.ollama.image.params",
         "digest": "sha256:9371364b27a52acac9d87f88bd93c9db1174d8d6ec57f6888925cdc1788871ff", "size": 65},
    ], "runner": "llamacpp", "format": "gguf",
}


def verify(path, expected):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError("manual_file_checksum_mismatch:" + Path(path).name)


def import_qwen(root, model):
    if model != MODEL_TAG:
        return False
    root = Path(root).resolve()
    sources = root / "qwen3.5-2b-q4_K_M"
    store = root / "ollama-models"
    blobs = store / "blobs"
    manifest = store / "manifests" / "registry.ollama.ai" / "library" / "qwen3.5" / "2b-q4_K_M"
    weights = [(sources / "model.gguf", MODEL_HASH), (sources / "mmproj.gguf", PROJECTOR_HASH)]
    if manifest.exists() and all((blobs / ("sha256-" + digest)).exists() for _, digest in weights):
        return True
    if not any(source.exists() or (blobs / ("sha256-" + digest)).exists() for source, digest in weights):
        return False
    for source, digest in weights:
        cached = blobs / ("sha256-" + digest)
        candidate = source if source.exists() else cached
        if not candidate.exists():
            raise ValueError("manual_qwen_file_missing:" + source.name)
        if not candidate.resolve().is_relative_to(root):
            raise ValueError("manual_asset_outside_model_directory")
        verify(candidate, digest)
    blobs.mkdir(parents=True, exist_ok=True)
    for entry in [MANIFEST["config"], *MANIFEST["layers"][2:]]:
        digest = entry["digest"].split(":", 1)[1]
        target = blobs / ("sha256-" + digest)
        if target.exists():
            verify(target, digest)
            continue
        url = "https://registry.ollama.ai/v2/library/qwen3.5/blobs/" + entry["digest"]
        with urlopen(url, timeout=30) as response:
            data = response.read(entry["size"] + 1)
        if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("manual_qwen_metadata_checksum_mismatch")
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(data)
        os.replace(temporary, target)
    for source, digest in weights:
        target = blobs / ("sha256-" + digest)
        if source.exists():
            os.replace(source, target)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary = manifest.with_suffix(".tmp")
    temporary.write_text(json.dumps(MANIFEST), encoding="utf-8")
    os.replace(temporary, manifest)
    return True


def manual_whisper(root, model):
    path = Path(root) / ("whisper-" + model)
    if not path.is_dir():
        return None
    files = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
    missing = [name for name in files if not (path / name).is_file()]
    if missing:
        raise ValueError("manual_whisper_files_missing:" + ",".join(missing))
    return str(path.resolve())
