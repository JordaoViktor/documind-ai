"""Workspace entities and role rules."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class Role(StrEnum):
    OWNER = "owner"
    MEMBER = "member"
    VIEWER = "viewer"


ROLE_RANK: dict[Role, int] = {
    Role.VIEWER: 1,
    Role.MEMBER: 2,
    Role.OWNER: 3,
}


def role_at_least(role: Role, minimum: Role) -> bool:
    return ROLE_RANK[role] >= ROLE_RANK[minimum]


def can_manage_members(role: Role) -> bool:
    return role is Role.OWNER


def can_write_documents(role: Role) -> bool:
    return role_at_least(role, Role.MEMBER)


def can_chat(role: Role) -> bool:
    return role_at_least(role, Role.VIEWER)


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            msg = "Workspace name must not be blank"
            raise ValueError(msg)
        return cleaned


class Workspace(BaseModel):
    id: UUID
    name: str
    created_by: UUID
    created_at: datetime
