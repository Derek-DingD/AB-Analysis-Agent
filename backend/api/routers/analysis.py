from typing import Optional
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, Response
from pydantic import BaseModel
import io

from ..deps import get_analysis_service
from app.agent.client.client import ModelAPIError

from ...config import DEFAULT_ENGINE, DEFAULT_PARSING_POLICY
from ...schemas.analysis import LocalAnalyzeRequest
from ...services.analysis_service import AnalysisService

router = APIRouter(tags=["analysis"])
LOGGER = logging.getLogger(__name__)


class ExportPdfRequest(BaseModel):
    markdown: str


@router.post("/export-pdf")
def export_pdf(request: ExportPdfRequest):
    try:
        from markdown_pdf import MarkdownPdf, Section

        pdf = MarkdownPdf(toc_level=0)
        pdf.add_section(Section(request.markdown))
        pdf_bytes = io.BytesIO()
        pdf.save(pdf_bytes)  # type: ignore
        pdf_bytes.seek(0)
        return Response(
            content=pdf_bytes.getvalue(),
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=report.pdf"}
        )
    except Exception:
        LOGGER.exception("Error generating PDF")
        raise HTTPException(status_code=500, detail="PDF generation failed")


@router.get("/download-file")
def download_file(
    file_path: str,
    analysis_service: AnalysisService = Depends(get_analysis_service)
):
    try:
        resolved_path = analysis_service.resolve_local_file_path(file_path)
        return Response(
            content=resolved_path.read_bytes(),
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename={resolved_path.name}"}
        )
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.exception("Error downloading file")
        raise HTTPException(status_code=500, detail=f"Download failed: {e}")


@router.post("/analyze-local")
def analyze_local_file(
    request: LocalAnalyzeRequest,
    engine: Optional[str] = Query(default=None),
    analysis_service: AnalysisService = Depends(get_analysis_service),
):
    try:
        return analysis_service.analyze_local(
            file_path=request.file_path,
            engine=engine or request.engine,
            parsing_policy=request.parsing_policy,
            pdf_text=request.pdf_text,
        )
    except ModelAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception:
        LOGGER.exception("Error during local analysis")
        raise HTTPException(status_code=500, detail="local analysis failed")


@router.post("/upload-pdf")
def upload_pdf(pdf_file: UploadFile = File(...)):
    try:
        import pdfplumber
        pdf_file.file.seek(0)
        with pdfplumber.open(pdf_file.file) as pdf:
            text_list = []
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_list.append(t)
            pdf_text = "\n".join(text_list)
        return {"ok": True, "pdf_text": pdf_text, "filename": pdf_file.filename}
    except Exception as e:
        LOGGER.exception("Error parsing PDF")
        raise HTTPException(status_code=500, detail=f"PDF parsing failed: {e}")


@router.post("/analyze")
def analyze_file(
    file: UploadFile = File(...),
    pdf_file: Optional[UploadFile] = File(default=None),
    pdf_text: Optional[str] = Form(default=None),
    engine: Optional[str] = Form(default=DEFAULT_ENGINE),
    parsing_policy: Optional[str] = Form(default=DEFAULT_PARSING_POLICY),
    experiment_plan_id: Optional[str] = Form(default=None),
    analysis_service: AnalysisService = Depends(get_analysis_service),
):
    try:
        return analysis_service.analyze_upload(
            file=file,
            pdf_file=pdf_file,
            pdf_text=pdf_text,
            engine=engine,
            parsing_policy=parsing_policy,
            experiment_plan_id=experiment_plan_id,
        )
    except ModelAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception:
        LOGGER.exception("Error during uploaded analysis")
        raise HTTPException(status_code=500, detail="uploaded analysis failed")
