"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [utils]
tags: [withdrawal, m2-l9, cypher, withdrawn-readers]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWN-READERS: the one predicate every reader uses to skip a relationship-evidence edge the
source withdrew (``_withdrawn``, M2-L9 contract v1). Relationship sync marks such an edge and
never deletes it; a strictly newer re-assertion removes the mark, so a reinstated edge passes
again. An edge that was never marked has no ``_withdrawn`` property and always passes.

The filter applies only with both ``withdrawn_edges_excluded_enabled`` and
``relationship_withdrawal_enabled`` on for the domain being read (``engine/config/domain_settings.py``;
the settings validator refuses the first without the second). Off, callers emit exactly the Cypher they did before. Every variable name here is a
code constant or a caller's own variable, passed through ``sanitize_label`` (C-009).
"""

from __future__ import annotations

from engine.config.domain_settings import domain_setting
from engine.utils.security import sanitize_label

# Reserved names for the relationship / path variables the readers bind only to test the mark.
# They start with an underscore so no spec-authored alias (validated identifiers) can collide.
WITHDRAWN_REL = "_wd"
WITHDRAWN_ITEM = "_wx"


def withdrawn_edges_excluded(domain_id: str) -> bool:
    """Whether readers of the domain ``domain_id`` skip withdrawn edges (both flags on for it)."""
    return domain_setting("WITHDRAWN_EDGES_EXCLUDED_ENABLED", domain_id) and domain_setting(
        "RELATIONSHIP_WITHDRAWAL_ENABLED", domain_id
    )


def live_edge(variable: str = WITHDRAWN_REL) -> str:
    """The relationship bound to ``variable`` is not withdrawn."""
    return f"coalesce({sanitize_label(variable)}._withdrawn, false) = false"


def live_path(path_variable: str) -> str:
    """No relationship of the path bound to ``path_variable`` is withdrawn (every hop, any length)."""
    item = WITHDRAWN_ITEM
    return f"all({item} IN relationships({sanitize_label(path_variable)}) WHERE coalesce({item}._withdrawn, false) = false)"
