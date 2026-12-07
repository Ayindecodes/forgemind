"""Request and response bodies in the contract's shape: camelCase on the wire."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from pydantic.alias_generators import to_camel


class Wire(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


class UserOut(Wire):
    id: str
    email: str
    name: str
    avatar_url: str | None
    github_login: str | None
    created_at: datetime


Role = Literal["owner", "admin", "developer", "reviewer", "viewer"]


class SessionOut(Wire):
    user: UserOut
    organization_id: str | None
    role: Role | None
    expires_at: datetime


class GitHubStartIn(Wire):
    next: str | None = None

    @field_validator("next")
    @classmethod
    def _path_on_this_app(cls, value: str | None) -> str | None:
        """A path on this app, never a full URL or a protocol-relative one."""
        if value is not None and (not value.startswith("/") or value.startswith("//")):
            raise ValueError("must be a path on this app")
        return value


class GitHubRedirectOut(Wire):
    url: str
    state: str


class GitHubCallbackIn(Wire):
    code: str = Field(min_length=1)
    state: str = Field(min_length=1)


class OkOut(Wire):
    ok: Literal[True] = True


class OrganizationOut(Wire):
    id: str
    name: str
    slug: str
    plan: Literal["free", "team", "enterprise"]
    created_at: datetime


class CreateOrganizationIn(Wire):
    name: str = Field(min_length=2, max_length=80)

    @field_validator("name")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("must be at least 2 characters")
        return value


class MemberOut(Wire):
    user: UserOut
    role: Role
    joined_at: datetime


class InviteMemberIn(Wire):
    email: EmailStr
    name: str = Field(min_length=1, max_length=80)
    role: Role


class UpdateMemberRoleIn(Wire):
    role: Role


class AuditTargetOut(Wire):
    type: str
    id: str
    label: str


class AuditEventOut(Wire):
    id: str
    actor_id: str
    actor_name: str
    action: str
    target: AuditTargetOut
    at: datetime


class AuditPageOut(Wire):
    items: list[AuditEventOut]
    next_cursor: str | None


class PermissionOut(Wire):
    name: str
    access: Literal["read", "write"]
    reason: str


class InstallationOut(Wire):
    id: str
    account_login: str
    account_type: Literal["user", "organization"]
    repository_selection: Literal["all", "selected"]
    permissions: list[PermissionOut]
    installed_at: datetime


class InstallationStateOut(Wire):
    installation: InstallationOut | None


class InstallCallbackIn(Wire):
    installation_id: str = Field(min_length=1)
    state: str = Field(min_length=1)


class GitHubRepositoryOut(Wire):
    github_id: int
    full_name: str
    private: bool
    default_branch: str
    description: str | None
    pushed_at: datetime
    connected_repository_id: str | None


class LanguageOut(Wire):
    name: str
    share: float


ConnectionStatus = Literal["connected", "analyzing", "error", "revoked"]


class RepositoryOut(Wire):
    id: str
    organization_id: str
    github_id: int
    full_name: str
    default_branch: str
    private: bool
    url: str
    status: ConnectionStatus
    status_message: str | None
    languages: list[LanguageOut]
    last_analyzed_commit: str | None
    last_analyzed_at: datetime | None
    open_findings: int
    latest_task_id: str | None
    pushed_at: datetime
    connected_at: datetime


class RepositoryPageOut(Wire):
    items: list[RepositoryOut]
    next_cursor: str | None


class EntryPointOut(Wire):
    path: str
    kind: Literal["server", "cli", "web", "worker", "library"]


class ModuleOut(Wire):
    name: str
    path: str
    description: str
    importance: Literal["core", "supporting", "peripheral"]


class DependencyOut(Wire):
    name: str
    version: str
    ecosystem: Literal["npm", "pypi", "cargo", "go", "maven", "other"]
    # Defaults keep analyses stored before BE-13 readable without a reindex.
    declared: bool = True
    path: str | None = Field(default=None, min_length=1)
    line: int | None = Field(default=None, ge=1)
    vulnerable: bool
    advisory_url: str | None


class DocumentOut(Wire):
    path: str
    title: str


class CodeReferenceOut(Wire):
    path: str = Field(min_length=1)
    line: int | None = Field(ge=1)


class ConcernOut(Wire):
    title: str
    detail: str
    evidence: list[CodeReferenceOut]


class RepositoryAnalysisOut(Wire):
    repository_id: str
    commit: str = Field(min_length=1)
    analyzed_at: datetime
    summary: str
    frameworks: list[str]
    entry_points: list[EntryPointOut]
    modules: list[ModuleOut]
    dependencies: list[DependencyOut]
    test_commands: list[str]
    build_commands: list[str]
    documentation: list[DocumentOut]
    concerns: list[ConcernOut]
    scanners: list[str] = Field(default_factory=list)
    advisories_dated: datetime | None = None


class DeclarationOut(Wire):
    name: str = Field(min_length=1)
    kind: Literal[
        "function",
        "class",
        "variable",
        "type",
        "interface",
        "enum",
        "module",
    ]
    path: str = Field(min_length=1)
    line: int = Field(ge=1)
    commit: str = Field(min_length=1)


class DeclarationPageOut(Wire):
    items: list[DeclarationOut]
    next_cursor: str | None = None


Severity = Literal["critical", "high", "medium", "low", "info"]
FindingStatus = Literal["open", "fixed", "dismissed"]


class FindingOut(Wire):
    id: str
    repository_id: str
    run_id: str | None
    title: str = Field(min_length=1)
    severity: Severity
    confidence: Literal["confirmed", "likely", "suspected"]
    category: Literal[
        "vulnerable_dependency",
        "exposed_credential",
        "injection",
        "deserialization",
        "xss",
        "access_control",
        "subprocess",
        "configuration",
        "missing_tests",
        "other",
    ]
    commit: str = Field(min_length=1)
    location: CodeReferenceOut
    evidence: str
    remediation: str
    advisory_url: str | None
    tool: str = Field(min_length=1)
    status: FindingStatus
    fixed_commit: str | None
    detected_at: datetime
    dismissed_at: datetime | None = None
    dismissed_by_id: str | None = None
    dismissed_by_name: str | None = None
    dismiss_reason: str | None = None
    dismiss_until: datetime | None = None


class FindingPageOut(Wire):
    items: list[FindingOut]
    next_cursor: str | None


class DismissFindingIn(Wire):
    reason: str = Field(min_length=1, max_length=500)
    until: datetime | None = None

    @field_validator("reason")
    @classmethod
    def _trimmed_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("until")
    @classmethod
    def _aware_until(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("must include a timezone")
        return value


class ConnectRepositoryIn(Wire):
    github_id: int
    full_name: str = Field(pattern=r"^[^/\s]+/[^/\s]+$")
