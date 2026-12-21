"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [hoprag, indexing]
tags: [hoprag, indexer, graph-construction, pseudo-query]
owner: engine-team
status: active
--- /L9_META ---

PARKED (CEG-KGE-PARK, operator decision 2026-11-14): HopRAG is parked. No runtime path
may construct, train or run it; its entry point raises
engine.kge.parked.ParkedSubsystemError. Code kept, not deleted — see
docs/PARKED_SUBSYSTEMS.md.

Graph index builder for HopRAG.

Orchestrates the full HopRAG index construction pipeline:
1. Load passages from graph vertices
2. Generate pseudo-queries (in-coming + out-coming) via LLM
3. Merge edges using hybrid similarity
4. Write edges to Neo4j graph

This runs as an offline batch process, not in the query path.
Triggered via admin subaction or scheduled job.

Consumes:
- engine.hoprag.config.HopRAGConfig
- engine.traversal.pseudo_query.PseudoQueryGenerator
- engine.traversal.edge_merger.EdgeMerger
- Neo4j graph driver for read/write

Integrates with:
- engine.handlers.handle_admin (trigger via admin subaction)
- engine.hoprag.config.HopRAGConfig (all parameters)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from engine.hoprag.config import HopRAGConfig
from engine.kge.parked import HOPRAG, require_unparked
from engine.traversal.edge_merger import EdgeMerger, EdgeTriplet, MergeResult
from engine.traversal.pseudo_query import (
    PassageQueries,
    PseudoQueryGenerator,
)


def _triplet_embedding(embedding: Any) -> Any:
    """Numpy array for a stored embedding, or None when absent."""
    return __import__("numpy").array(embedding) if embedding else None


def _edge_triplet(passage_id: str, triplet: Any) -> EdgeTriplet:
    """One merge-ready edge triplet from a generated question."""
    return EdgeTriplet(
        vertex_id=passage_id,
        question=triplet.question,
        keywords=triplet.keywords,
        embedding=_triplet_embedding(triplet.embedding),
    )


def _edge_triplets(passage_queries: list[PassageQueries]) -> tuple[list[EdgeTriplet], list[EdgeTriplet]]:
    """Outgoing and incoming triplets for every generated passage query."""
    outgoing_triplets: list[EdgeTriplet] = []
    incoming_triplets: list[EdgeTriplet] = []
    for pq in passage_queries:
        outgoing_triplets.extend(_edge_triplet(pq.passage_id, triplet) for triplet in pq.outgoing)
        incoming_triplets.extend(_edge_triplet(pq.passage_id, triplet) for triplet in pq.incoming)
    return outgoing_triplets, incoming_triplets


def _edge_dict(edge: Any) -> dict[str, Any]:
    """Graph-store payload for one merged edge."""
    return {
        "source_id": edge.source_id,
        "target_id": edge.target_id,
        "similarity": edge.similarity,
        "question": edge.source_question,
        "jaccard_score": edge.jaccard_score,
        "cosine_score": edge.cosine_score,
    }


logger = logging.getLogger(__name__)


class GraphStore(Protocol):
    """Protocol for graph store operations."""

    async def fetch_passages(
        self,
        label: str,
        batch_size: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Fetch passage vertices from the graph.

        Args:
            label: Node label to fetch.
            batch_size: Number of passages per batch.
            offset: Starting offset for pagination.

        Returns:
            List of dicts with 'id' and 'text' keys.
        """

    async def write_edges(
        self,
        edges: list[dict[str, Any]],
        edge_type: str = "HOPRAG_EDGE",
    ) -> int:
        """Write directed edges to the graph.

        Args:
            edges: List of edge dicts with source_id, target_id, properties.
            edge_type: Neo4j relationship type.

        Returns:
            Number of edges written.
        """

    async def get_vertex_count(self, label: str) -> int:
        """Count vertices with given label.

        Args:
            label: Node label to count.

        Returns:
            Number of vertices.
        """


@dataclass
class IndexBuildResult:
    """Result of a graph index build operation.

    Attributes:
        passages_processed: Number of passages analyzed.
        questions_generated: Total pseudo-queries generated.
        edges_created: Number of edges written to graph.
        density_limit: Computed density limit.
        execution_time_s: Total build time in seconds.
        errors: List of error messages.
    """

    passages_processed: int = 0
    questions_generated: int = 0
    edges_created: int = 0
    density_limit: int = 0
    execution_time_s: float = 0.0
    errors: list[str] = field(default_factory=list)


class GraphIndexBuilder:
    """Builds HopRAG graph-structured index.

    Orchestrates the full pipeline:
    1. Fetch passages from graph
    2. Generate pseudo-queries per passage
    3. Merge pseudo-queries into directed edges
    4. Write edges to graph

    Usage::

        builder = GraphIndexBuilder(
            config=HopRAGConfig(enabled=True),
            query_generator=pseudo_gen,
            graph_store=neo4j_store,
        )
        result = await builder.build(passage_label="Passage")
        logger.info("Created %d edges", result.edges_created)
    """

    def __init__(
        self,
        config: HopRAGConfig,
        query_generator: PseudoQueryGenerator,
        graph_store: GraphStore,
        edge_merger: EdgeMerger | None = None,
    ) -> None:
        """Initialize GraphIndexBuilder.

        Args:
            config: HopRAG configuration.
            query_generator: Pseudo-query generator with LLM.
            graph_store: Graph store for read/write.
            edge_merger: Optional edge merger (created from config if None).

        Raises:
            ParkedSubsystemError: While HopRAG is parked.
        """
        require_unparked(HOPRAG)
        self._config = config
        self._query_gen = query_generator
        self._store = graph_store
        self._merger = edge_merger or EdgeMerger(
            density_factor=config.edge_density_factor,
            min_similarity=config.min_similarity_threshold,
            max_edges_per_vertex=config.max_edges_per_vertex,
        )

    async def build(
        self,
        passage_label: str = "Passage",
    ) -> IndexBuildResult:
        """Build the complete HopRAG graph index.

        Args:
            passage_label: Neo4j node label for passage vertices.

        Returns:
            IndexBuildResult with build statistics.
        """
        start_time = time.monotonic()
        result = IndexBuildResult()

        if not self._config.enabled:
            logger.warning("HopRAG indexer skipped — hoprag.enabled=False")
            return result

        try:
            await self._build_index(passage_label, result)
        # broad-except retained (#642): any store failure is recorded on the build result (parked module)
        except Exception as exc:
            error_msg = f"Index build failed: {exc!s}"
            logger.exception(error_msg)
            result.errors.append(error_msg)

        result.execution_time_s = time.monotonic() - start_time

        logger.info(
            "GraphIndexBuilder complete: %d passages, %d questions, %d edges in %.1fs",
            result.passages_processed,
            result.questions_generated,
            result.edges_created,
            result.execution_time_s,
        )

        return result

    async def _build_index(self, passage_label: str, result: IndexBuildResult) -> None:
        """Run the index pipeline and write statistics onto ``result``."""
        vertex_count = await self._store.get_vertex_count(passage_label)
        logger.info("Found %d %s vertices", vertex_count, passage_label)
        if vertex_count == 0:
            return
        all_passage_queries = await self._collect_passage_queries(passage_label, vertex_count, result)
        for pq in all_passage_queries:
            result.questions_generated += len(pq.incoming) + len(pq.outgoing)
        outgoing_triplets, incoming_triplets = _edge_triplets(all_passage_queries)
        merge_result: MergeResult = self._merger.merge_edges(
            outgoing_triplets=outgoing_triplets,
            incoming_triplets=incoming_triplets,
            vertex_count=vertex_count,
        )
        result.density_limit = merge_result.density_limit
        await self._write_merged_edges(merge_result, result)

    async def _collect_passage_queries(
        self,
        passage_label: str,
        vertex_count: int,
        result: IndexBuildResult,
    ) -> list[PassageQueries]:
        """Fetch passages in batches and generate pseudo-queries."""
        all_passage_queries: list[PassageQueries] = []
        offset = 0
        batch_size = self._config.index_batch_size
        while offset < vertex_count:
            passages = await self._store.fetch_passages(
                label=passage_label,
                batch_size=batch_size,
                offset=offset,
            )
            if not passages:
                break
            batch_queries = self._query_gen.generate_batch(
                passages=passages,
                n_incoming=self._config.n_incoming_questions,
                m_outgoing=self._config.m_outgoing_questions,
            )
            all_passage_queries.extend(batch_queries)
            result.passages_processed += len(passages)
            offset += batch_size
            logger.info(
                "Processed %d/%d passages",
                result.passages_processed,
                vertex_count,
            )
        return all_passage_queries

    async def _write_merged_edges(self, merge_result: MergeResult, result: IndexBuildResult) -> None:
        """Write merged HopRAG edges to the graph store."""
        edge_dicts = [_edge_dict(edge) for edge in merge_result.edges]
        if not edge_dicts:
            return
        edges_written = await self._store.write_edges(
            edges=edge_dicts,
            edge_type="HOPRAG_EDGE",
        )
        result.edges_created = edges_written
