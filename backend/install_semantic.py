"""Manual, pinned ModelScope downloads. Inference never downloads files."""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent
FILES = json.loads((ROOT / "semantic_weights.json").read_text())
MODELS = ROOT / "data/models"


def install(repo, name, digest):
    import requests
    target = MODELS / repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        with target.open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() != digest:
                raise ValueError(f"Existing file mismatch: {target}")
        return
    url = f"https://www.modelscope.cn/models/{repo}/resolve/master/{name}"
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        sha = hashlib.sha256()
        with requests.get(url, stream=True, timeout=(15, 90)) as response:
            response.raise_for_status()
            with path.open("wb") as out:
                for block in response.iter_content(1024**2):
                    out.write(block)
                    sha.update(block)
        if sha.hexdigest() != digest:
            raise ValueError(f"Unexpected digest: {name}")
        path.rename(target)
        print(repo, name, "OK", flush=True)
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as pool:
        tasks = [pool.submit(install, repo, name, digest)
                 for repo, files in FILES.items() for name, digest in files.items()]
        for task in tasks:
            task.result()
