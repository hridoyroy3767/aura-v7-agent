"""Typed errors — every failure the contract names, and nothing else.

A tool or adapter that needs a new error code stops and raises NotImplemented rather
than inventing one: an unnamed failure is a failure nobody handles.
"""
from __future__ import annotations
from enum import Enum


class Code(str, Enum):
    # policy / approval
    E_POLICY_DENY = "E_POLICY_DENY"
    E_SCOPE_DENIED = "E_SCOPE_DENIED"
    E_APPROVAL_MISMATCH = "E_APPROVAL_MISMATCH"
    E_APPROVAL_EXPIRED = "E_APPROVAL_EXPIRED"
    E_CONFIRM_TIMEOUT = "E_CONFIRM_TIMEOUT"      # the card was left unanswered
    E_UNTRUSTED_INSTRUCTION = "E_UNTRUSTED_INSTRUCTION"
    E_PAYLOAD_TOO_LARGE = "E_PAYLOAD_TOO_LARGE"
    E_VERB_MALFORMED = "E_VERB_MALFORMED"
    # schema / routing
    E_SCHEMA_INVALID = "E_SCHEMA_INVALID"
    E_RUNTIME_DOWN = "E_RUNTIME_DOWN"
    E_TIMEOUT = "E_TIMEOUT"
    E_TOOL_TIMEOUT = "E_TOOL_TIMEOUT"            # a tool ran past its own deadline
    E_IPC_AUTH = "E_IPC_AUTH"
    # providers
    E_PROVIDER_429 = "E_PROVIDER_429"
    E_PROVIDER_5XX = "E_PROVIDER_5XX"
    E_PROVIDER_UNAVAILABLE = "E_PROVIDER_UNAVAILABLE"
    E_CONFIG_MISSING = "E_CONFIG_MISSING"
    # execution / verification
    E_TOOL_FAILED = "E_TOOL_FAILED"
    E_SANDBOX_ESCAPE = "E_SANDBOX_ESCAPE"        # a ceiling was exceeded
    E_VAULT_LOCKED = "E_VAULT_LOCKED"            # the secret store is locked
    E_VERIFY_FAILED = "E_VERIFY_FAILED"
    E_STEP_BUDGET = "E_STEP_BUDGET"
    E_CANCELLED = "E_CANCELLED"
    # release
    E_UPGRADE_REFUSED = "E_UPGRADE_REFUSED"


class AuraError(Exception):
    """Base: carries a contract code so the UI can say something specific."""

    code: Code = Code.E_TOOL_FAILED
    retryable: bool = False

    def __init__(self, message: str = "", *, code: Code | None = None, retryable: bool | None = None):
        super().__init__(message or self.code.value)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable

    def to_dict(self) -> dict:
        return {"code": self.code.value, "message": str(self), "retryable": self.retryable}


class PolicyDenied(AuraError):
    code = Code.E_POLICY_DENY


class ScopeDenied(AuraError):
    code = Code.E_SCOPE_DENIED


class ApprovalInvalid(AuraError):
    code = Code.E_APPROVAL_MISMATCH


class SchemaInvalid(AuraError):
    code = Code.E_SCHEMA_INVALID


class ProviderError(AuraError):
    code = Code.E_PROVIDER_5XX
    retryable = True


class ProviderRateLimited(ProviderError):
    code = Code.E_PROVIDER_429


class ProviderUnavailable(ProviderError):
    code = Code.E_PROVIDER_UNAVAILABLE


class ConfigMissing(AuraError):
    code = Code.E_CONFIG_MISSING


class ToolFailed(AuraError):
    code = Code.E_TOOL_FAILED


class VerifyFailed(AuraError):
    code = Code.E_VERIFY_FAILED


class StepBudgetExceeded(AuraError):
    code = Code.E_STEP_BUDGET


class UpgradeRefused(AuraError):
    code = Code.E_UPGRADE_REFUSED


class Cancelled(AuraError):
    code = Code.E_CANCELLED
