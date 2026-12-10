from pathlib import Path
from typing import Literal

from pydantic import Field

from corag_db.settings import DbSettings


class Settings(DbSettings):
    AMQP_URL: str
    SCANS_DIR: Path
    RAG_ADDR: str
    RAG_INDEX_TIMEOUT_S: float = Field(1800, gt=0)
    LLM_BASE_URL: str
    LLM_MODEL: str
    OCR_MODEL: str = "deepseek-ai/DeepSeek-OCR"
    HF_HOME: Path = Path("models/hf")
    OCR_MODE: Literal["tiny", "small", "base", "large", "gundam"] = "tiny"
    OCR_DPI: int = Field(200, gt=0)
    OCR_UNLOAD_AFTER_JOB: bool = True
    OCR_ATTENTION: Literal["eager", "flash_attention_2"] = "eager"
