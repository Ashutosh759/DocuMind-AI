from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import Settings
from app.collections.schemas import (
    CollectionCreateRequest,
    CollectionDetailResponse,
    CollectionDocumentResponse,
    CollectionListResponse,
    CollectionResponse,
    CollectionUpdateRequest,
)
from app.collections.service import CollectionNotFoundError, CollectionService
from app.documents.schemas import DocumentResponse

router = APIRouter(prefix="/collections", tags=["collections"])


def get_collection_service(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> CollectionService:
    settings: Settings = request.app.state.settings
    return CollectionService(session, settings=settings)


@router.post("", response_model=CollectionResponse, status_code=201)
def create_collection(
    body: CollectionCreateRequest,
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> CollectionResponse:
    collection = service.create(name=body.name, description=body.description)
    return CollectionResponse.model_validate(collection)


@router.get("", response_model=CollectionListResponse)
def list_collections(
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> CollectionListResponse:
    return CollectionListResponse(
        items=[
            CollectionResponse.model_validate(collection)
            for collection in service.list()
        ]
    )


@router.get("/{collection_id}", response_model=CollectionDetailResponse)
def get_collection(
    collection_id: UUID,
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> CollectionDetailResponse:
    collection, documents = service.get_detail(collection_id)
    return CollectionDetailResponse(
        **CollectionResponse.model_validate(collection).model_dump(),
        documents=[
            DocumentResponse.model_validate(document) for document in documents
        ],
    )


@router.patch("/{collection_id}", response_model=CollectionResponse)
def update_collection(
    collection_id: UUID,
    body: CollectionUpdateRequest,
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> CollectionResponse:
    collection = service.update(
        collection_id,
        name=body.name,
        description=body.description,
        update_description="description" in body.model_fields_set,
    )
    return CollectionResponse.model_validate(collection)


@router.delete("/{collection_id}", status_code=204)
def delete_collection(
    collection_id: UUID,
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> Response:
    service.delete(collection_id)
    return Response(status_code=204)


@router.put(
    "/{collection_id}/documents/{document_id}",
    response_model=CollectionDocumentResponse,
    status_code=201,
)
def add_document(
    collection_id: UUID,
    document_id: UUID,
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> CollectionDocumentResponse:
    association = service.add_document(collection_id, document_id)
    return CollectionDocumentResponse(
        collection_id=association.collection_id,
        document_id=association.document_id,
        created_at=association.created_at,
    )


@router.delete(
    "/{collection_id}/documents/{document_id}",
    status_code=204,
)
def remove_document(
    collection_id: UUID,
    document_id: UUID,
    service: Annotated[CollectionService, Depends(get_collection_service)],
) -> Response:
    service.remove_document(collection_id, document_id)
    return Response(status_code=204)


def install_collection_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(CollectionNotFoundError)
    async def collection_not_found_handler(
        _request: Request,
        exc: CollectionNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
