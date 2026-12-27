"""AURA Dynamic Skill Engine (v13.26).

Three skill levels, one lifecycle, zero permission grants of their own:

* knowledge  — SKILL.md instruction packages executed through the normal
  Planner → Policy → Executor path (the skill only adds reviewed context).
* learned    — reusable routines drafted from SUCCESSFUL multi-step runs
  (RecipeStore bridge); nothing activates without the user's approval.
* executable — code packages with a strict manifest. Execution runs only
  behind an OFF-by-default engine toggle + a per-digest trust approval, in a
  separate timeout-killed process (NOT a sandbox — see
  manager.EXECUTABLE_EXECUTION_NOTE).

The central PolicyEngine still decides every single step. A skill can
never widen permissions, read secrets, or bypass approval.
"""
from .manager import SkillManager  # noqa: F401

__all__ = ["SkillManager"]
