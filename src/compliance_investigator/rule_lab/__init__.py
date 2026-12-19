"""Rule Lab: an analyst's question about one rule, investigated by a model through read-only tools.

The model decides which tools to call and recommends PROPOSE_CHANGE, HOLD or LEAVE_AS_IS; the deterministic
validator in :mod:`.validate` decides whether that recommendation is supported before the analyst sees it.
Nothing here writes to rules or sources, runs generated code or SQL, or reaches a live system.
"""

from .session import RuleLabSession, effective_decision

__all__ = ["RuleLabSession", "effective_decision"]
