"""Narrow typed exceptions for AgentBox."""


class AgentBoxError(Exception):
    """Base exception for all expected AgentBox failures."""


class ConfigError(AgentBoxError):
    """Raised when task, policy, manifest, or workspace input is invalid."""


class PolicyError(AgentBoxError):
    """Raised when a policy rule cannot be evaluated cleanly."""


class PathSafetyError(ConfigError):
    """Raised when a workspace path attempts traversal or invalid syntax."""


class SandboxError(AgentBoxError):
    """Raised when Docker container lifecycle or IPC fails unexpectedly."""


class TraceIntegrityError(AgentBoxError):
    """Raised when a trace file fails schema or hash-chain verification."""
