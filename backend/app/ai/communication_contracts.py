"""Strictly typed Pydantic v2 contracts for Phase 4.11 Citizen Communication Intelligence."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CommunicationDraftModelOutput(BaseModel):
    """Strict structured output returned by LLMGateway for citizen-facing communication drafts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    draft_message: str = Field(min_length=15, max_length=2000)
    verified_facts_used: list[str] = Field(default_factory=list, max_length=10)
    tone_note: str = Field(min_length=5, max_length=300)

    @field_validator("draft_message", "tone_note", mode="before")
    @classmethod
    def _clean_text(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed if trimmed else None
        return value

    @field_validator("verified_facts_used")
    @classmethod
    def _clean_facts(cls, items: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for item in items:
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned[:240])
        return out
