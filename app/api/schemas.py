"""The shapes of the API's requests and replies."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class GenerateRequest(BaseModel):
    """What a customer may send: one scenario name, and nothing else."""

    model_config = ConfigDict(extra="forbid")
    scenario: Literal["small", "standard", "large"]


class GenerateReply(BaseModel):
    calls: int
    total_tokens: int
    cost_nano_dollars: int


class UsedAndLimit(BaseModel):
    used: int
    limit: int


class UsageReply(BaseModel):
    plan: str
    calls: UsedAndLimit
    tokens: UsedAndLimit
    cost_nano_dollars: int
