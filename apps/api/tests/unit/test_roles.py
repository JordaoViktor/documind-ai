"""Role rules tests."""

from documind.domain.workspace import (
    Role,
    can_chat,
    can_manage_members,
    can_write_documents,
    role_at_least,
)


def test_role_ordering() -> None:
    assert role_at_least(Role.OWNER, Role.OWNER)
    assert role_at_least(Role.OWNER, Role.MEMBER)
    assert role_at_least(Role.MEMBER, Role.VIEWER)
    assert not role_at_least(Role.VIEWER, Role.MEMBER)


def test_permissions() -> None:
    assert can_manage_members(Role.OWNER)
    assert not can_manage_members(Role.MEMBER)
    assert can_write_documents(Role.MEMBER)
    assert not can_write_documents(Role.VIEWER)
    assert can_chat(Role.VIEWER)
