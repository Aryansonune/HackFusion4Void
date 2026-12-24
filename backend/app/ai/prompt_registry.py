"""Versioned Prompt Registry keeping system instructions isolated from untrusted user data."""

from collections.abc import Mapping
import re

from app.ai.contracts import (
    PromptDefinition,
    PromptMetadata,
    PromptRenderResult,
)
from app.ai.errors import PromptNotFoundError, PromptRenderError
from app.ai.prompts import (
    COMMUNICATION_PROMPTS,
    FOUNDATION_PROMPTS,
    INTAKE_PROMPTS,
    RAG_PROMPTS,
    RECOMMENDATION_PROMPTS,
    TRIAGE_PROMPTS,
)

_DISALLOWED_DELIMITER_RE = re.compile(
    r"</?untrusted_grievance_data[^>]*>",
    re.IGNORECASE,
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_prompt_variable_value(value: str, *, max_length: int) -> str:
    """Strip unsafe control bytes and XML delimiter spoofing from untrusted prompt variables."""
    if not isinstance(value, str):
        raise PromptRenderError("Prompt variable values must be strings.")
    cleaned = _CONTROL_CHAR_RE.sub("", value)
    cleaned = _DISALLOWED_DELIMITER_RE.sub("[STRIPPED_TAG]", cleaned).strip()
    if len(cleaned) > max_length:
        raise PromptRenderError(
            f"Prompt variable length {len(cleaned)} exceeds allowed limit {max_length}."
        )
    if not cleaned:
        raise PromptRenderError("Prompt variable value must not be blank after sanitization.")
    return cleaned


class PromptRegistry:
    """Explicitly versioned store for Section 4.1 and shared AI prompt templates."""

    def __init__(self, *, load_defaults: bool = True) -> None:
        self._versions: dict[str, dict[str, PromptDefinition]] = {}
        self._latest_version: dict[str, str] = {}
        if load_defaults:
            for prompt in (
                *COMMUNICATION_PROMPTS,
                *FOUNDATION_PROMPTS,
                *INTAKE_PROMPTS,
                *RAG_PROMPTS,
                *RECOMMENDATION_PROMPTS,
                *TRIAGE_PROMPTS,
            ):
                self.register(prompt)

    def register(self, definition: PromptDefinition) -> None:
        """Register a versioned prompt definition; rejects conflicting duplicates."""
        pid = definition.metadata.prompt_id
        ver = definition.metadata.version
        existing = self._versions.get(pid, {}).get(ver)
        if existing is not None:
            if existing != definition:
                raise PromptRenderError(
                    f"Conflicting duplicate registration for '{pid}' version '{ver}'."
                )
            return

        # Verify every declared variable placeholder is present in user_template and NEVER in system_instruction.
        for spec in definition.variables:
            placeholder = f"{{{spec.name}}}"
            if placeholder in definition.system_instruction:
                raise PromptRenderError(
                    f"System instruction for '{pid}@{ver}' must not interpolate variable '{spec.name}'."
                )
            if placeholder not in definition.user_template:
                raise PromptRenderError(
                    f"User template for '{pid}@{ver}' is missing variable placeholder '{spec.name}'."
                )

        self._versions.setdefault(pid, {})[ver] = definition
        self._latest_version[pid] = ver

    def get(self, prompt_id: str, *, version: str | None = None) -> PromptDefinition:
        """Fetch an exact prompt version (or latest registered version if omitted)."""
        versions = self._versions.get(prompt_id)
        if not versions:
            raise PromptNotFoundError(prompt_id, version)
        resolved_ver = version if version is not None else self._latest_version.get(prompt_id)
        if resolved_ver is None or resolved_ver not in versions:
            raise PromptNotFoundError(prompt_id, version)
        return versions[resolved_ver]

    def list_prompts(self) -> tuple[PromptMetadata, ...]:
        """Return immutable metadata entries for all registered prompts in deterministic order."""
        items: list[PromptMetadata] = []
        for pid in sorted(self._versions):
            for ver in sorted(self._versions[pid]):
                items.append(self._versions[pid][ver].metadata)
        return tuple(items)

    def render(
        self,
        prompt_id: str,
        *,
        variables: Mapping[str, str],
        version: str | None = None,
    ) -> PromptRenderResult:
        """Render a versioned prompt cleanly separating static system rules from sanitized user data."""
        definition = self.get(prompt_id, version=version)
        spec_by_name = {spec.name: spec for spec in definition.variables}

        unknown_keys = sorted(k for k in variables if k not in spec_by_name)
        if unknown_keys:
            raise PromptRenderError(
                f"Unknown prompt variables for '{prompt_id}@{definition.metadata.version}': "
                f"{', '.join(unknown_keys)}"
            )

        sanitized_vars: dict[str, str] = {}
        for spec in definition.variables:
            if spec.name not in variables:
                if spec.required:
                    raise PromptRenderError(
                        f"Missing required variable '{spec.name}' for '{prompt_id}@{definition.metadata.version}'."
                    )
                sanitized_vars[spec.name] = ""
                continue
            sanitized_vars[spec.name] = sanitize_prompt_variable_value(
                variables[spec.name],
                max_length=spec.max_length,
            )

        try:
            rendered_user = definition.user_template.format(**sanitized_vars)
        except Exception as exc:
            raise PromptRenderError(
                f"Failed to format user template for '{prompt_id}@{definition.metadata.version}'."
            ) from exc

        return PromptRenderResult(
            metadata=definition.metadata,
            system_instruction=definition.system_instruction,
            user_content=rendered_user,
        )


default_prompt_registry = PromptRegistry(load_defaults=True)
