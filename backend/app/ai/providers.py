"""Reviewed local implementations. No dynamic imports from settings or media."""
import hashlib
import io
import wave
from dataclasses import dataclass
from importlib.metadata import version
from importlib.util import find_spec
from functools import lru_cache
from pathlib import Path
from typing import Callable

from PIL import Image, ImageOps
from install_voice import SHA, WEIGHT
from ..pipeline import ProcessingError
from .contracts import Settings


@dataclass(frozen=True)
class LocalProvider:
    kind: str
    name: str
    package: str
    model: str
    devices: tuple[str,...]
    ready: Callable
    infer: Callable

    @property
    def revision(self):
        return self.model + " / " + version(self.package)


class ProviderRegistry:
    def __init__(self):
        self.items = {}

    def register(self, spec: LocalProvider):
        if not isinstance(spec,LocalProvider) or spec.kind in self.items or not callable(spec.infer):
            raise ValueError("Provider 配置无效或重复注册")
        self.items[spec.kind] = spec


def gpu_memory():
    try:
        import torch
        if torch.cuda.is_available():
            return torch.cuda.mem_get_info()[0]//1048576
    except (ImportError, RuntimeError, OSError):
        pass
    return 0


def schedule(spec, config):
    if config.device=="cpu" or "cuda" not in spec.devices:
        if config.device=="cuda":
            raise ProcessingError("所选模型不支持 GPU")
        return "cpu"
    if gpu_memory()>=config.min_free_mb:
        return "cuda"
    if config.device=="cuda":
        raise ProcessingError("CUDA 不可用或显存低于设定阈值")
    return "cpu"


def ocr_dir():
    return Path(find_spec("rapidocr").origin).parent/"models"


WEIGHTS = {
    "ch_ppocr_mobile_v2.0_cls_mobile.onnx":"e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
    "PP-OCRv6_det_small.onnx":"090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
    "PP-OCRv6_rec_small.onnx":"6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
}


@lru_cache(maxsize=64)
def verified(path, size, modified, digest):
    with path.open("rb") as source:
        return hashlib.file_digest(source,"sha256").hexdigest()==digest


def valid(path, digest):
    try:
        stat=path.stat()
        return verified(path,stat.st_size,stat.st_mtime_ns,digest)
    except OSError:
        return False


def ocr_ready():
    return all(valid(ocr_dir()/name,digest) for name,digest in WEIGHTS.items())


@lru_cache(maxsize=1)
def ocr_engine(threads, threshold):
    import torch  # Load torch DLLs before ONNX Runtime on Windows.
    from rapidocr import RapidOCR
    if not ocr_ready():
        raise ProcessingError("RapidOCR 本地权重不完整")
    return RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads":threads,
                            "EngineConfig.onnxruntime.inter_op_num_threads":1,
                            "Global.text_score":threshold, "Global.log_level":"error"})


def recognize(data, config, device, check):
    import numpy as np
    with Image.open(io.BytesIO(data), formats=["PNG","JPEG","WEBP"]) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGB")
    result = ocr_engine(config.threads,config.threshold)(np.asarray(image)[:,:,::-1].copy())
    records = []
    if result.txts:
        for text, score, points in zip(result.txts,result.scores,result.boxes, strict=True):
            if not text.strip() or score < config.threshold:
                continue
            x,y = [max(0,int(v)) for v in points.min(axis=0)]
            right,bottom = [int(v) for v in points.max(axis=0)]
            records.append(dict(text=text,score=float(score),x=x,y=y,
                                width=min(image.width,right)-x,height=min(image.height,bottom)-y))
    return records


def transcribe(data, config, device, check):
    import torch
    import whisper
    import numpy as np
    if not WEIGHT.is_file() or hashlib.sha256(WEIGHT.read_bytes()).hexdigest()!=SHA:
        raise ProcessingError("请先安装并校验 Whisper tiny 本地权重")
    torch.set_num_threads(config.threads)
    records = []
    model = None
    try:
        model = whisper.load_model(str(WEIGHT),device=device)
        with wave.open(io.BytesIO(data)) as wav:
            total = wav.getnframes()
            start = 0
            while start < total:
                check(15+int(78*start/total),"语音转写与时间对齐")
                samples = np.frombuffer(wav.readframes(16000*30),dtype="<i2").astype(np.float32)/32768
                if not len(samples):
                    raise ProcessingError("波形数据不完整")
                if np.abs(samples).max() > .001:
                    result = model.transcribe(samples, language=None if config.language=="auto" else config.language,
                                              verbose=None, fp16=device=="cuda", temperature=0,
                                              condition_on_previous_text=False)
                    for seg in result["segments"]:
                        a = round(seg["start"]*1000)
                        b = min(round(seg["end"]*1000),len(samples)//16)
                        if seg["text"].strip() and b>a:
                            records.append(dict(text=seg["text"],start_ms=start//16+a,end_ms=start//16+b))
                start += len(samples)
        return records
    finally:
        del model
        if device=="cuda":
            torch.cuda.empty_cache()


registry = ProviderRegistry()
registry.register(LocalProvider("ocr","RapidOCR","rapidocr","PP-OCRv6 small",("cpu",),ocr_ready,recognize))
registry.register(LocalProvider("transcription","Whisper","openai-whisper","tiny multilingual "+SHA[:12],
                               ("cpu","cuda"),lambda:valid(WEIGHT,SHA),transcribe))


def settings(db,kind):
    from ..models import ModelSetting
    row = db.get(ModelSetting, kind)
    if row:
        return Settings.model_validate_json(row.config)
    return Settings(device="cpu" if kind=="ocr" else "auto", min_free_mb=2048 if kind=="llm" else 1536)


