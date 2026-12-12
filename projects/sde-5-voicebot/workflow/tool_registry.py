"""Allow-listed tool registry with scope, argument, and policy validation."""

from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from workflow.policy import PolicyDecision, PolicyMatrix
from workflow.schemas import ToolRegistryError, ToolSpec, WorkflowStep


ToolHandler = Callable[[Mapping[str, Any]], Dict[str, Any]]


@dataclass(frozen=True)
class RegisteredTool:
    """Bundle pairing an allow-listed ToolSpec with its deterministic handler."""

    spec: ToolSpec
    handler: ToolHandler


class ToolRegistry:
    """Allow-listed registry ensuring only validated, permitted tools can run."""

    def __init__(self, policy_matrix: Optional[PolicyMatrix] = None) -> None:
        self._tools: Dict[str, RegisteredTool] = {}
        self._policy = policy_matrix or PolicyMatrix()

    @property
    def policy_matrix(self) -> PolicyMatrix:
        """PolicyMatrix enforced by this registry."""
        return self._policy

    def register(self, spec: ToolSpec, handler: ToolHandler) -> None:
        """Register a tool specification and handler in the allow-list."""
        if not isinstance(spec, ToolSpec):
            raise ToolRegistryError("spec must be a ToolSpec instance.")
        if not callable(handler):
            raise ToolRegistryError("handler must be callable.")
        if spec.tool_id in self._tools:
            raise ToolRegistryError(f"Tool '{spec.tool_id}' is already registered.")
        self._tools[spec.tool_id] = RegisteredTool(spec=spec, handler=handler)

    def is_registered(self, tool_id: str) -> bool:
        """Return True if tool_id is in the allow-list."""
        return tool_id in self._tools

    def get_spec(self, tool_id: str) -> ToolSpec:
        """Return the ToolSpec for tool_id or raise ToolRegistryError."""
        entry = self._tools.get(tool_id)
        if entry is None:
            raise ToolRegistryError(f"Unknown or non-allow-listed tool '{tool_id}'.")
        return entry.spec

    def get_handler(self, tool_id: str) -> ToolHandler:
        """Return the handler for tool_id or raise ToolRegistryError."""
        entry = self._tools.get(tool_id)
        if entry is None:
            raise ToolRegistryError(f"Unknown or non-allow-listed tool '{tool_id}'.")
        return entry.handler

    def list_tools(self) -> List[ToolSpec]:
        """Return all registered ToolSpecs."""
        return [entry.spec for entry in self._tools.values()]

    def validate_step(
        self,
        step: WorkflowStep,
        granted_scopes: Iterable[str],
    ) -> PolicyDecision:
        """Verify tool exists in allow-list and passes all policy & argument checks."""
        spec = self.get_spec(step.tool_id)
        return self._policy.evaluate_step(step, spec, granted_scopes)
