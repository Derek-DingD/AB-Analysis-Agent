from typing import Optional

from pydantic import BaseModel

from ..config import DEFAULT_ENGINE, DEFAULT_PARSING_POLICY


class LocalAnalyzeRequest(BaseModel):
    file_path: str
    engine: Optional[str] = DEFAULT_ENGINE
    parsing_policy: Optional[str] = DEFAULT_PARSING_POLICY
    pdf_text: Optional[str] = None
