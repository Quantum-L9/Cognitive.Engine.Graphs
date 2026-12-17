"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
--- /L9_META ---
"""
from __future__ import annotations
import logging
import math
from dataclasses import dataclass, field
from typing import Any
import numpy as np
from engine.config.schema import KGESpec
from engine.config.settings import settings
from engine.kge.parked import COMPOUND_E3D, require_unparked
from engine.kge.transformations import Rotation, Scale, Transformation3D

logger = logging.getLogger(__name__)
_NORM_EPS = 1e-12
_MIN_SCALE = 1e-3

@dataclass
class CompoundE3DConfig:
    embedding_dim: int = 256
    learning_rate: float = 1e-3
    margin: float = 1.0
    negative_sample_size: int = 64
    regularization: float = 1e-5
    max_epochs: int = 200
    batch_size: int = 512
    training_relations: list[str] = field(default_factory=list)

    @classmethod
    def from_kge_spec(cls, spec: KGESpec):
        return cls(embedding_dim=spec.embeddingdim, training_relations=list(spec.trainingrelations))

    @classmethod
    def from_settings(cls):
        config = cls(embedding_dim=settings.kge_embedding_dim)
        if config.embedding_dim != 256:
            logger.warning("KGE embedding_dim=%d differs from schema default (256).", config.embedding_dim)
        return config

class CompoundE3D:
    def __init__(self, config: CompoundE3DConfig) -> None:
        require_unparked(COMPOUND_E3D)
        self.config = config
        self.dim = config.embedding_dim
        self._entity_embeddings: dict = {}
        self._relation_embeddings: dict = {}
        self._trained = False
        self._head_ops: dict = {}
        self._tail_ops: dict = {}
        self._platt_alpha: float = 1.0
        self._platt_beta: float = 0.0

    def train(self, triples, epochs=None):
        if not settings.kge_enabled:
            logger.warning("KGE training skipped — kge_enabled=False")
            return {"status": "skipped", "reason": "kge_enabled=False"}
        epochs = epochs or self.config.max_epochs
        entities: set[str] = set()
        relations: set[str] = set()
        for h, r, t in triples:
            entities.update([h, t])
            relations.add(r)
        rng = np.random.default_rng()
        bound = np.sqrt(6.0 / self.dim)
        for eid in entities:
            if eid not in self._entity_embeddings:
                self._entity_embeddings[eid] = rng.uniform(-bound, bound, size=self.dim)
        for rid in relations:
            if rid not in self._relation_embeddings:
                self._relation_embeddings[rid] = rng.uniform(-bound, bound, size=self.dim)
        self._build_relation_operators(sorted(relations), rng)
        entity_list = list(entities)
        losses: list[float] = []
        order = list(triples)
        for _ in range(epochs):
            epoch_loss = 0.0
            rng.shuffle(order)
            for h, r, t in order:
                pos_score = self._distance(h, r, t)
                neg_t = entity_list[int(rng.integers(len(entity_list)))]
                neg_score = self._distance(h, r, neg_t)
                loss = max(0.0, self.config.margin + pos_score - neg_score)
                epoch_loss += loss
                if loss > 0:
                    self._margin_sgd_step(h, r, t, neg_t)
            losses.append(epoch_loss / max(len(triples), 1))
        self._trained = True
        return {"status": "completed", "epochs": epochs, "final_loss": losses[-1] if losses else 0.0,
                "num_entities": len(entities), "num_relations": len(relations)}

    def _build_relation_operators(self, relations, rng) -> None:
        for relation in relations:
            if relation in self._head_ops:
                continue
            axis = rng.normal(size=3)
            norm = np.linalg.norm(axis).item()
            if norm < _NORM_EPS:
                axis = np.array([0.0, 0.0, 1.0])
                norm = 1.0
            unit = axis / norm
            self._head_ops[relation] = [Rotation(angle=0.0, axis=(unit[0].item(), unit[1].item(), unit[2].item())), Scale(factor=1.0)]
            self._tail_ops[relation] = []

    def _effective_ops(self, relation):
        mode = getattr(self.config, "scoring_mode", "complete")
        head_ops = [] if mode == "tail" else list(self._head_ops.get(relation, []))
        tail_ops = [] if mode == "head" else list(self._tail_ops.get(relation, []))
        return head_ops, tail_ops

    @staticmethod
    def _rotation_derivative(op, x):
        out = np.zeros_like(x)
        ax = np.array(op.axis, dtype=np.float64)
        norm = np.linalg.norm(ax).item()
        if norm < 1e-9:
            return out
        ax = ax / norm
        rad = math.radians(op.angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        for i in range(0, len(x) - 2, 3):
            v = x[i : i + 3]
            out[i : i + 3] = -sin_a * v + cos_a * np.cross(ax, v) + sin_a * ax * np.dot(ax, v)
        return out

    @classmethod
    def _cascade_backward(cls, ops, x, upstream):
        inputs = []
        current = x
        for op in ops:
            inputs.append(current)
            current = op.apply(current)
        grad = upstream
        param_grads = [0.0] * len(ops)
        for k in range(len(ops) - 1, -1, -1):
            op, x_in = ops[k], inputs[k]
            if isinstance(op, Scale):
                param_grads[k] = np.dot(grad, x_in).item()
                grad = op.factor * grad
            elif isinstance(op, Rotation):
                param_grads[k] = np.dot(grad, cls._rotation_derivative(op, x_in)).item()
                grad = op.inverse().apply(grad)
            else:
                raise TypeError(f"CompoundE3D operator {type(op).__name__} has no training gradient")
        return grad, param_grads

    @staticmethod
    def _stepped_ops(ops, grads, lr):
        stepped = []
        for op, g in zip(ops, grads, strict=True):
            if isinstance(op, Scale):
                stepped.append(Scale(factor=max(_MIN_SCALE, op.factor - lr * g)))
            elif isinstance(op, Rotation):
                stepped.append(Rotation(angle=math.degrees(math.radians(op.angle) - lr * g), axis=op.axis))
            else:
                stepped.append(op)
        return stepped

    def _compound_sgd_step(self, head, relation, tail, neg_tail) -> None:
        from engine.kge.beam_search import _CascadeTransformation
        lr = self.config.learning_rate
        head_ops, tail_ops = self._effective_ops(relation)
        h_emb = self._entity_embeddings[head]
        r_emb = self._relation_embeddings[relation]
        t_emb = self._entity_embeddings[tail]
        n_emb = self._entity_embeddings[neg_tail]
        head_tx = _CascadeTransformation(head_ops)
        tail_tx = _CascadeTransformation(tail_ops)
        mapped_h = head_tx.apply(h_emb.copy())
        pos = mapped_h + r_emb - tail_tx.apply(t_emb.copy())
        neg = mapped_h + r_emb - tail_tx.apply(n_emb.copy())
        g_pos = pos / max(np.linalg.norm(pos).item(), _NORM_EPS)
        g_neg = neg / max(np.linalg.norm(neg).item(), _NORM_EPS)
        grad_h, head_param_grads = self._cascade_backward(head_ops, h_emb, g_pos - g_neg)
        grad_t, tail_grads_pos = self._cascade_backward(tail_ops, t_emb, -g_pos)
        grad_n, tail_grads_neg = self._cascade_backward(tail_ops, n_emb, g_neg)
        entity_deltas: dict = {}
        for eid, delta in ((head, -lr * grad_h), (tail, -lr * grad_t), (neg_tail, -lr * grad_n)):
            entity_deltas[eid] = entity_deltas[eid] + delta if eid in entity_deltas else delta
        for eid, delta in entity_deltas.items():
            self._entity_embeddings[eid] = self._entity_embeddings[eid] + delta
        self._relation_embeddings[relation] = r_emb - lr * (g_pos - g_neg)
        if head_ops:
            self._head_ops[relation] = self._stepped_ops(head_ops, head_param_grads, lr)
        if tail_ops:
            tail_param_grads = [a + b for a, b in zip(tail_grads_pos, tail_grads_neg, strict=True)]
            self._tail_ops[relation] = self._stepped_ops(tail_ops, tail_param_grads, lr)

    def _margin_sgd_step(self, head, relation, tail, neg_tail) -> None:
        if relation in self._head_ops:
            self._compound_sgd_step(head, relation, tail, neg_tail)
            return
        lr = self.config.learning_rate
        h_emb = self._entity_embeddings[head]
        r_emb = self._relation_embeddings[relation]
        pos = h_emb + r_emb - self._entity_embeddings[tail]
        neg = h_emb + r_emb - self._entity_embeddings[neg_tail]
        g_pos = pos / max(np.linalg.norm(pos).item(), _NORM_EPS)
        g_neg = neg / max(np.linalg.norm(neg).item(), _NORM_EPS)
        entity_deltas: dict = {}
        for eid, delta in ((head, -lr * (g_pos - g_neg)), (tail, lr * g_pos), (neg_tail, -lr * g_neg)):
            entity_deltas[eid] = entity_deltas[eid] + delta if eid in entity_deltas else delta
        for eid, delta in entity_deltas.items():
            self._entity_embeddings[eid] = self._entity_embeddings[eid] + delta
        self._relation_embeddings[relation] = r_emb - lr * (g_pos - g_neg)

    def score_triple(self, head, relation, tail) -> float:
        if not self._trained:
            return 0.0
        dist = self._distance(head, relation, tail)
        return float(1.0 / (1.0 + np.exp(dist - self.config.margin)))

    def embed(self, entity_id):
        return self._entity_embeddings.get(entity_id)

    def predict_tail(self, head, relation, candidates=None, top_k=10):
        if not self._trained:
            return []
        pool = candidates or list(self._entity_embeddings.keys())
        scored = [(eid, self.score_triple(head, relation, eid)) for eid in pool]
        scored.sort(key=lambda x: -x[1])
        return scored[:top_k]

    def similarity(self, entity_a, entity_b) -> float:
        ea = self._entity_embeddings.get(entity_a)
        eb = self._entity_embeddings.get(entity_b)
        if ea is None or eb is None:
            return 0.0
        dot = np.dot(ea, eb)
        norm = np.linalg.norm(ea) * np.linalg.norm(eb)
        return float(dot / norm) if norm > 1e-9 else 0.0

    def compute_kge_scores(self, head, relation, candidate_ids):
        return {cid: self.score_triple(head, relation, cid) for cid in candidate_ids}

    def _distance(self, head, relation, tail) -> float:
        h_emb = self._entity_embeddings.get(head)
        t_emb = self._entity_embeddings.get(tail)
        r_emb = self._relation_embeddings.get(relation)
        if h_emb is None or t_emb is None:
            return float("inf")
        if r_emb is None:
            return float("inf")
        if relation not in self._head_ops:
            return float(np.linalg.norm((h_emb + r_emb) - t_emb))
        from engine.kge.beam_search import _CascadeTransformation
        head_ops, tail_ops = self._effective_ops(relation)
        transformed_h = _CascadeTransformation(head_ops).apply(h_emb.copy())
        transformed_t = _CascadeTransformation(tail_ops).apply(t_emb.copy())
        distance: float = np.linalg.norm(transformed_h + r_emb - transformed_t).item()
        return distance

    def calibrate_platt(self, val_distances, val_labels) -> None:
        if not val_distances or len(val_distances) != len(val_labels):
            raise ValueError("calibrate_platt: val_distances and val_labels must be non-empty and equal length.")
        from scipy.optimize import minimize
        d = np.array(val_distances, dtype=np.float64)
        y = np.array(val_labels, dtype=np.float64)
        def nll(params):
            alpha, beta = params
            logit = -(alpha * d - beta)
            prob = 1.0 / (1.0 + np.exp(-logit))
            prob = np.clip(prob, 1e-9, 1 - 1e-9)
            nll_value: float = -np.sum(y * np.log(prob) + (1 - y) * np.log(1 - prob))
            return nll_value
        result = minimize(nll, x0=[1.0, 0.0], method="L-BFGS-B")
        self._platt_alpha, self._platt_beta = (float(result.x[0]), float(result.x[1]))

    def build_icp_centroid(self, account_ids):
        if not account_ids:
            raise ValueError("build_icp_centroid: account_ids must be non-empty.")
        embeddings = []
        for aid in account_ids:
            emb = self._entity_embeddings.get(aid)
            if emb is None:
                raise ValueError(f"build_icp_centroid: entity '{aid}' not found in embedding table. Run train() first.")
            embeddings.append(emb)
        centroid = np.mean(np.stack(embeddings, axis=0), axis=0)
        self._icp_centroid = centroid
        return centroid

    def score_against_icp(self, candidate_id, relation) -> float:
        if not hasattr(self, "_icp_centroid"):
            raise RuntimeError("score_against_icp: ICP centroid not built. Call build_icp_centroid(account_ids) first.")
        icp_key = "__ICP_CENTROID__"
        prior = self._entity_embeddings.get(icp_key)
        self._entity_embeddings[icp_key] = self._icp_centroid
        try:
            raw_dist = self._distance(candidate_id, relation, icp_key)
        finally:
            if prior is None:
                del self._entity_embeddings[icp_key]
            else:
                self._entity_embeddings[icp_key] = prior
        logit = -(self._platt_alpha * raw_dist - self._platt_beta)
        prob = 1.0 / (1.0 + np.exp(-logit))
        return float(np.clip(prob, 0.0, 1.0))
