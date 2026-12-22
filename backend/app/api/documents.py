from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import Settings
from app.core.enums import DocumentProcessingStatus
from app.documents.loaders import DocumentValidationError
from app.documents.schemas import (
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentSortField,
    DocumentSortOrder,
)
from app.documents.service import (
    DocumentNotFoundError,
    DocumentProcessingFailedError,
    DocumentService,
)
from app.documents.storage import DocumentStorageError


def get_document_service(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> DocumentService:
    settings: Settings = request.app.state.settings
    return DocumentService(session, settings=settings)


router = APIRouter(tags=["documents"])


@router.post("", response_model=DocumentResponse, status_code=201)
def upload_document(
    file: Annotated[UploadFile, File(...)],
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentResponse:
    try:
        document = service.upload(
            filename=file.filename,
            content_type=file.content_type,
            stream=file.file,
        )
        return DocumentResponse.model_validate(document)
    finally:
        file.file.close()


@router.get("", response_model=DocumentListResponse)
def list_documents(
    service: Annotated[DocumentService, Depends(get_document_service)],
    processing_status: DocumentProcessingStatus | None = None,
    collection_id: UUID | None = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    sort_by: DocumentSortField = "created_at",
    sort_order: DocumentSortOrder = "desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentListResponse:
    documents, total = service.list_documents(
        processing_status=processing_status,
        collection_id=collection_id,
        search=search,
        sort_by=sort_by,
        descending=sort_order == "desc",
        limit=limit,
        offset=offset,
    )
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(document) for document in documents],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentDetailResponse)
def get_document(
    document_id: UUID,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentDetailResponse:
    document, extracted_text = service.get_document(document_id)
    return DocumentDetailResponse(
        **DocumentResponse.model_validate(document).model_dump(),
        extracted_text=extracted_text,
    )


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> Response:
    service.delete(document_id)
    return Response(status_code=204)


def install_document_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DocumentProcessingFailedError)
    async def processing_error_handler(
        _request: Request,
        exc: DocumentProcessingFailedError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": str(exc), "document_id": str(exc.document_id)},
        )

    @app.exception_handler(DocumentValidationError)
    async def validation_error_handler(
        _request: Request,
        exc: DocumentValidationError,
    ) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(DocumentNotFoundError)
    async def not_found_handler(
        _request: Request,
        exc: DocumentNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(DocumentStorageError)
    async def storage_error_handler(
        _request: Request,
        _exc: DocumentStorageError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"detail": "Document storage operation failed"},
        )
