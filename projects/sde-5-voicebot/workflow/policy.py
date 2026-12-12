"""Policy matrix enforcement and argument security validation for W4 workflows."""

from dataclasses import dataclass
import math
import re
from typing import Any, Dict, FrozenSet, Iterable, Mapping, Optional, Tuple

from workflow.schemas import (
    ArgRule,
    PolicyViolationError,
    RiskLevel,
    ToolSpec,
    WorkflowStep,
)


POLICY_MAX_RETRIES = 3
POLICY_MAX_TIMEOUT_SECONDS = 30.0
MOCK_EXECUTION_ONLY = True

_MALICIOUS_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("path_traversal", re.compile(r"(?:\.\./|\.\.\\|\.\.$)")),
    ("shell_injection", re.compile(r"(?:;|&&|\|\||\||`|\$\(|\$\{)")),
    ("html_script", re.compile(r"(?:<\s*script|javascript\s*:)", re.IGNORECASE)),
    (
        "sql_injection",
        re.compile(r"(?:\bdrop\s+table\b|\bunion\s+select\b|;--|'\s*or\s*'1'\s*=\s*'1)", re.IGNORECASE),
    ),
    ("external_uri", re.compile(r"(?:https?|ftp|file)://", re.IGNORECASE)),
)


@dataclass(frozen=True)
class PolicyDecision:
    """Evaluated policy decision for a single workflow step."""

    requires_approval: bool
    effective_timeout_seconds: float
    effective_max_retries: int
    validated_scopes: FrozenSet[str]


class PolicyMatrix:
    """Central security and safety policy matrix for workflow steps and tools."""

    def __init__(
        self,
        max_retries: int = POLICY_MAX_RETRIES,
        max_timeout_seconds: float = POLICY_MAX_TIMEOUT_SECONDS,
        mock_only: bool = MOCK_EXECUTION_ONLY,
    ) -> None:
        self.max_retries = max_retries
        self.max_timeout_seconds = max_timeout_seconds
        self.mock_only = mock_only

    def evaluate_step(
        self,
        step: WorkflowStep,
        tool_spec: ToolSpec,
        granted_scopes: Iterable[str],
    ) -> PolicyDecision:
        """Validate a step against the policy matrix and return its PolicyDecision."""
        if self.mock_only and not tool_spec.allowed_in_mock_mode:
            raise PolicyViolationError(
                f"Tool '{tool_spec.tool_id}' is not permitted in mock-only execution mode."
            )

        self.validate_target_resource(step.target_resource)
        validated_scopes = self.validate_scopes(step, tool_spec, granted_scopes)
        requires_approval = self.resolve_approval_requirement(step, tool_spec)
        effective_retries = self.validate_retries(step, tool_spec)
        effective_timeout = self.validate_timeout(step, tool_spec)
        self.validate_arguments(step.arguments, tool_spec.arg_schema)

        return PolicyDecision(
            requires_approval=requires_approval,
            effective_timeout_seconds=effective_timeout,
            effective_max_retries=effective_retries,
            validated_scopes=validated_scopes,
        )

    def validate_target_resource(self, target_resource: str) -> None:
        """Reject dangerous or external target resources."""
        for label, pattern in _MALICIOUS_PATTERNS:
            if pattern.search(target_resource):
                raise PolicyViolationError(
                    f"Target resource '{target_resource}' rejected due to {label}."
                )

    def validate_scopes(
        self,
        step: WorkflowStep,
        tool_spec: ToolSpec,
        granted_scopes: Iterable[str],
    ) -> FrozenSet[str]:
        """Verify granted scopes cover tool requirements without privilege escalation."""
        granted = frozenset(granted_scopes)
        step_scopes = frozenset(step.permission_scopes)

        escalated = step_scopes - granted
        if escalated:
            raise PolicyViolationError(
                f"Step '{step.step_id}' requests ungranted scopes: {sorted(escalated)}."
            )

        required = frozenset(tool_spec.required_scopes)
        missing_from_plan = required - granted
        if missing_from_plan:
            raise PolicyViolationError(
                f"Step '{step.step_id}' missing required tool scopes: {sorted(missing_from_plan)}."
            )

        if step_scopes:
            missing_from_step = required - step_scopes
            if missing_from_step:
                raise PolicyViolationError(
                    f"Step '{step.step_id}' permission_scopes omit required scopes: {sorted(missing_from_step)}."
                )

        return required

    def resolve_approval_requirement(self, step: WorkflowStep, tool_spec: ToolSpec) -> bool:
        """Determine whether approval is required; consequential actions cannot bypass."""
        policy_requires = tool_spec.is_consequential or tool_spec.risk_level in (
            RiskLevel.MEDIUM,
            RiskLevel.HIGH,
        )
        if policy_requires and step.requires_approval is False:
            raise PolicyViolationError(
                f"Step '{step.step_id}' uses consequential/elevated-risk tool '{tool_spec.tool_id}' "
                "and cannot disable approval."
            )
        if step.requires_approval is True:
            return True
        return policy_requires

    def validate_retries(self, step: WorkflowStep, tool_spec: ToolSpec) -> int:
        """Enforce bounded retries only for idempotent tools."""
        if step.max_retries > self.max_retries:
            raise PolicyViolationError(
                f"Step '{step.step_id}' max_retries={step.max_retries} exceeds policy limit {self.max_retries}."
            )
        if step.max_retries > 0 and not tool_spec.is_idempotent:
            raise PolicyViolationError(
                f"Step '{step.step_id}' cannot enable retries for non-idempotent tool '{tool_spec.tool_id}'."
            )
        return step.max_retries

    def validate_timeout(self, step: WorkflowStep, tool_spec: ToolSpec) -> float:
        """Enforce bounded execution timeout."""
        timeout = (
            step.timeout_seconds
            if step.timeout_seconds is not None
            else tool_spec.default_timeout_seconds
        )
        if timeout <= 0 or timeout > self.max_timeout_seconds:
            raise PolicyViolationError(
                f"Step '{step.step_id}' timeout={timeout}s outside allowed range (0, {self.max_timeout_seconds}]."
            )
        return float(timeout)

    def validate_arguments(
        self,
        arguments: Mapping[str, Any],
        arg_schema: Mapping[str, ArgRule],
    ) -> None:
        """Validate argument presence, types, bounds, and malicious payloads."""
        if not isinstance(arguments, Mapping):
            raise PolicyViolationError("Tool arguments must be a mapping.")

        unknown_keys = set(arguments.keys()) - set(arg_schema.keys())
        if unknown_keys:
            raise PolicyViolationError(
                f"Unexpected out-of-scope argument(s): {sorted(unknown_keys)}."
            )

        for arg_name, rule in arg_schema.items():
            if arg_name not in arguments or arguments[arg_name] is None:
                if rule.required:
                    raise PolicyViolationError(f"Missing required argument '{arg_name}'.")
                continue

            value = arguments[arg_name]
            self._validate_arg_value(arg_name, value, rule)

    def _validate_arg_value(self, arg_name: str, value: Any, rule: ArgRule) -> None:
        if rule.arg_type == "str":
            if not isinstance(value, str):
                raise PolicyViolationError(f"Argument '{arg_name}' must be a string.")
            self._check_safe_string(arg_name, value)
            if rule.min_length is not None and len(value) < rule.min_length:
                raise PolicyViolationError(
                    f"Argument '{arg_name}' length {len(value)} < minimum {rule.min_length}."
                )
            if rule.max_length is not None and len(value) > rule.max_length:
                raise PolicyViolationError(
                    f"Argument '{arg_name}' length {len(value)} > maximum {rule.max_length}."
                )
            if rule.pattern is not None and not re.fullmatch(rule.pattern, value):
                raise PolicyViolationError(
                    f"Argument '{arg_name}' does not match allowed pattern."
                )
        elif rule.arg_type == "int":
            if not isinstance(value, int) or isinstance(value, bool):
                raise PolicyViolationError(f"Argument '{arg_name}' must be an int.")
            self._check_numeric_bounds(arg_name, value, rule)
        elif rule.arg_type == "float":
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(float(value))
            ):
                raise PolicyViolationError(f"Argument '{arg_name}' must be a finite number.")
            self._check_numeric_bounds(arg_name, float(value), rule)
        elif rule.arg_type == "bool":
            if not isinstance(value, bool):
                raise PolicyViolationError(f"Argument '{arg_name}' must be a bool.")

        if rule.allowed_values is not None and value not in rule.allowed_values:
            raise PolicyViolationError(
                f"Argument '{arg_name}' value '{value}' is outside allowed scope {rule.allowed_values}."
            )

    def _check_numeric_bounds(self, arg_name: str, value: float, rule: ArgRule) -> None:
        if rule.min_value is not None and value < rule.min_value:
            raise PolicyViolationError(
                f"Argument '{arg_name}' value {value} < minimum {rule.min_value}."
            )
        if rule.max_value is not None and value > rule.max_value:
            raise PolicyViolationError(
                f"Argument '{arg_name}' value {value} > maximum {rule.max_value}."
            )

    def _check_safe_string(self, arg_name: str, value: str) -> None:
        for ch in value:
            if ord(ch) < 32:
                raise PolicyViolationError(
                    f"Argument '{arg_name}' contains forbidden control character."
                )
        for label, pattern in _MALICIOUS_PATTERNS:
            if pattern.search(value):
                raise PolicyViolationError(
                    f"Argument '{arg_name}' rejected due to malicious payload ({label})."
                )
