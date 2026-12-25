"""Explicit, checksum-verified installation. Inference never downloads files."""
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

SHA = "65147644a518d12f04e32d6f3b26facc3f8dd46e5390956a9424a650c0ce22b9"
WEIGHT = Path(__file__).resolve().parent / "data/models/tiny.pt"


def install():
    WEIGHT.parent.mkdir(exist_ok=True, parents=True)
    if WEIGHT.exists():
        if hashlib.sha256(WEIGHT.read_bytes()).hexdigest() != SHA:
            raise RuntimeError("已有权重摘要异常，请先备份并移走该文件")
        return
    for host in ("openaipublic.azureedge.net", "openaipublic.blob.core.windows.net"):
        try:
            url = f"https://{host}/main/whisper/models/{SHA}/tiny.pt"
            with urlopen(url, timeout=40) as response:
                data = response.read(80000000)
            if hashlib.sha256(data).hexdigest()!=SHA:
                raise ValueError("模型摘要不符")
            with NamedTemporaryFile(dir=WEIGHT.parent, delete=False) as temp:
                temp.write(data)
            os.rename(temp.name,WEIGHT)
            return
        except (OSError, ValueError) as exc:
            print(host, exc)
    raise RuntimeError("语音模型未安装")


if __name__=="__main__":
    install()
    print("Whisper tiny OK")

