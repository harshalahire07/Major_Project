from __future__ import annotations

import asyncio
import logging
from typing import Optional

from app.core.config import settings
from app.services.embeddings.base import EmbeddingProvider
from app.services.embeddings.bge_provider import BGEEmbeddingProvider
from app.services.retrieval.base import RetrievalProvider
from app.services.retrieval.faiss_retriever import FAISSRetriever
from app.services.pipeline.verification_provider import VerificationProvider, NLIVerificationProvider
from app.services.llm.base import LLMProvider
from app.services.llm.ollama_provider import OllamaQwenProvider

logger = logging.getLogger(__name__)


class ModelRegistry:
    """
    Centralized singleton registry for AI/ML models.
    Pre-warms and reuses models across requests to eliminate
    the 45-60s per-request model loading overhead.
    """
    _embedding_provider: Optional[EmbeddingProvider] = None
    _retriever: Optional[RetrievalProvider] = None
    _verification_provider: Optional[VerificationProvider] = None
    _llm_provider: Optional[LLMProvider] = None
    _initialized: bool = False

    @classmethod
    def initialize(cls) -> None:
        """Initialize and pre-warm models during application startup."""
        if cls._initialized:
            logger.info("ModelRegistry is already initialized.")
            return

        logger.info("Pre-warming ModelRegistry singletons...")
        
        # 1. Initialize BGE Embedding Provider
        try:
            if cls._embedding_provider is None:
                cls._embedding_provider = BGEEmbeddingProvider(model_name=settings.embedding_model_name)
                logger.info("BGEEmbeddingProvider initialized successfully.")
        except Exception as e:
            logger.error("Failed to pre-warm BGEEmbeddingProvider: %s", e)

        # 2. Initialize FAISS Retriever
        try:
            if cls._retriever is None and cls._embedding_provider is not None:
                cls._retriever = FAISSRetriever(dimension=cls._embedding_provider.dimension)
                logger.info("FAISSRetriever initialized successfully.")
        except Exception as e:
            logger.error("Failed to pre-warm FAISSRetriever: %s", e)

        # 3. Initialize DeBERTa NLI Verification Provider
        try:
            if cls._verification_provider is None:
                cls._verification_provider = NLIVerificationProvider(model_name=settings.verification_model_name)
                logger.info("NLIVerificationProvider initialized successfully.")
        except Exception as e:
            logger.error("Failed to pre-warm NLIVerificationProvider: %s", e)

        # 4. Initialize and pre-warm Ollama LLM Provider
        try:
            if cls._llm_provider is None:
                cls._llm_provider = OllamaQwenProvider()
                import httpx
                with httpx.Client(trust_env=False, timeout=60.0) as client:
                    client.post(
                        f"{settings.ollama_base_url.rstrip('/')}/api/generate",
                        json={"model": settings.llm_model_name, "prompt": "", "keep_alive": "30m"},
                    )
                logger.info("OllamaQwenProvider initialized and pre-warmed.")
        except Exception as e:
            logger.error("Failed to initialize OllamaQwenProvider: %s", e)

        cls._initialized = True
        logger.info("ModelRegistry pre-warming complete.")

    @classmethod
    def get_embedding_provider(cls) -> EmbeddingProvider:
        if cls._embedding_provider is None:
            logger.info("Lazy-initializing BGEEmbeddingProvider...")
            cls._embedding_provider = BGEEmbeddingProvider(model_name=settings.embedding_model_name)
        return cls._embedding_provider

    @classmethod
    def get_retriever(cls) -> RetrievalProvider:
        if cls._retriever is None:
            emb = cls.get_embedding_provider()
            logger.info("Lazy-initializing FAISSRetriever...")
            cls._retriever = FAISSRetriever(dimension=emb.dimension)
        return cls._retriever

    @classmethod
    def get_verification_provider(cls) -> VerificationProvider:
        if cls._verification_provider is None:
            logger.info("Lazy-initializing NLIVerificationProvider...")
            cls._verification_provider = NLIVerificationProvider(model_name=settings.verification_model_name)
        return cls._verification_provider

    @classmethod
    def get_llm_provider(cls) -> LLMProvider:
        if cls._llm_provider is None:
            cls._llm_provider = OllamaQwenProvider()
        return cls._llm_provider

    @classmethod
    def shutdown(cls) -> None:
        """Clean up model resources during shutdown."""
        logger.info("Cleaning up ModelRegistry singletons...")
        cls._embedding_provider = None
        cls._retriever = None
        cls._verification_provider = None
        cls._llm_provider = None
        cls._initialized = False
