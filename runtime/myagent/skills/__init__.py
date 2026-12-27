"""AURA Dynamic Skill Engine (v13.26).

Three skill levels, one lifecycle, zero permission grants of their own:

* knowledge  — SKILL.md instruction packages executed through the normal
  Planner → Policy → Executor path (the skill only adds reviewed context).
* learned    — reusable routines drafted from SUCCESSFUL multi-step runs
  (RecipeStore bridge); nothing activates without the user's approval.
* executable — code packages with a strict manifest. Registration and
  validation are implemented; EXECUTION STAYS DISABLED on this build
  (a child process is not a sandbox — see manager.EXECUTABLE_EXECUTION_NOTE).

The central PolicyEngine still decides every single step. A skill can
never widen permissions, read secrets, or bypass approval.
"""
from .manager import SkillManager  # noqa: F401

__all__ = ["SkillManager"]
