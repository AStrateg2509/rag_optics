"""Постраничный инференс DeepSeek-OCR в рабочем потоке."""

import gc
import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import httpx
import pymupdf

from corag_ocr.settings import Settings

MODES = {
    "tiny": (512, 512),
    "small": (640, 640),
    "base": (1024, 1024),
    "large": (1280, 1280),
    "gundam": (1024, 640),
}
PROMPT = "<image>\n<|grounding|>Convert the document to markdown."
log = logging.getLogger(__name__)


async def unload_ollama(settings: Settings):
    url = settings.LLM_BASE_URL.rstrip("/").removesuffix("/v1") + "/api/generate"
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(url, json={"model": settings.LLM_MODEL, "keep_alive": 0})
        response.raise_for_status()


def page_count(path: Path) -> int:
    with pymupdf.open(path) as doc:
        return len(doc)


class OcrEngine(Protocol):
    def load(self) -> None: ...
    def recognize(self, path: Path, page_number: int) -> str: ...
    def unload(self) -> None: ...


class DeepSeekOcrEngine:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = self.tokenizer = None

    def load(self):
        import torch
        from transformers import AutoModel, AutoTokenizer

        if self.model is None:
            options = dict(trust_remote_code=True, cache_dir=str(self.settings.HF_HOME / "hub"))
            self.tokenizer = AutoTokenizer.from_pretrained(self.settings.OCR_MODEL, **options)
            self.model = (
                AutoModel.from_pretrained(
                    self.settings.OCR_MODEL,
                    **options,
                    use_safetensors=True,
                    torch_dtype=torch.bfloat16,
                    _attn_implementation=self.settings.OCR_ATTENTION,
                )
                .eval()
                .to("cuda")
            )

    def recognize(self, path: Path, page_number: int):
        import torch

        base, image = MODES[self.settings.OCR_MODE]
        with TemporaryDirectory() as directory, pymupdf.open(path) as doc:
            png = Path(directory) / "page.png"
            doc[page_number - 1].get_pixmap(dpi=self.settings.OCR_DPI, alpha=False).save(png)
            with torch.inference_mode():
                result = self.model.infer(
                    self.tokenizer,
                    prompt=PROMPT,
                    image_file=str(png),
                    output_path=directory,
                    base_size=base,
                    image_size=image,
                    crop_mode=self.settings.OCR_MODE == "gundam",
                    eval_mode=True,
                )
            if not isinstance(result, str):
                raise ValueError("модель не вернула Markdown")
            log.info("[ocr] пик CUDA %.0f MiB", torch.cuda.max_memory_reserved() / 2**20)
            # eval_mode возвращает также координаты областей. Для RAG нужен текст.
            return re.sub(
                r"<\|ref\|>.*?<\|/ref\|>\s*<\|det\|>.*?<\|/det\|>", "", result, flags=re.DOTALL
            ).strip()

    def unload(self):
        import torch

        self.model = self.tokenizer = None
        gc.collect()
        torch.cuda.empty_cache()
