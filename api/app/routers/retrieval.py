from fastapi import APIRouter, Depends

from app.core.auth import AuthContext, require_scope
from app.core.security import ADMIN_SCOPE
from app.schemas.common import error_responses
from app.schemas.retrieval import CitationOut, RetrievedChunkOut, SearchRequest, SearchResponse
from app.services.retrieval.citations import citation_for
from app.services.retrieval.factory import get_embedding_provider, get_reranker
from app.services.retrieval.providers import EmbeddingProvider, Reranker
from app.services.retrieval.service import search

router = APIRouter(prefix="/v1/retrieval", tags=["retrieval"])


@router.post("/search", response_model=SearchResponse, responses=error_responses(401, 403))
async def search_endpoint(
    body: SearchRequest,
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    reranker: Reranker = Depends(get_reranker),
) -> SearchResponse:
    """Admin-keys-only "search playground" (widget keys get 403 via
    require_scope). The same `search()` the Phase 4 agent will call
    in-process -- this endpoint only adds the citation label on top."""
    results = await search(
        auth.tenant_id,
        body.query,
        top_k=body.top_k,
        rerank_top_n=body.rerank_top_n,
        embedding_provider=embedding_provider,
        reranker=reranker,
    )
    return SearchResponse(
        query=body.query,
        results=[
            RetrievedChunkOut(
                **chunk.model_dump(),
                citation=CitationOut(
                    **citation_for(
                        chunk_id=chunk.chunk_id,
                        document_id=chunk.document_id,
                        filename=chunk.filename,
                        section=chunk.section,
                        page=chunk.page,
                    ).__dict__
                ),
            )
            for chunk in results
        ],
    )
