# -*- coding: utf-8 -*-
"""audit-meta 审计场景工具的请求与响应契约。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator

from core.mcp.base import MCPRequest, check_limit
from services.web.scene.constants import (
    SCENE_RISK_COUNT_DEFAULT_MONTHS,
    SceneRole,
    SceneStatus,
)


class ListAuditScenesRequest(MCPRequest):
    model_config = ConfigDict(strict=True)

    keyword: str | None = Field(None, description="按场景名称或描述做包含匹配，省略则列出所有可见场景。")
    page: PositiveInt = Field(1, description="页码，从 1 开始。")
    page_size: PositiveInt = Field(20, validate_default=True, description="每页场景数，响应过大时请调小。")

    @field_validator("page_size")
    @classmethod
    def validate_page_size(cls, value):
        check_limit(value, "MCP_SCENE_MAX_PAGE_SIZE")
        return value


class GetAuditSceneDetailsRequest(MCPRequest):
    model_config = ConfigDict(strict=True)

    scene_ids: list[PositiveInt] = Field(min_length=1, description="场景 ID 列表，按首次出现的顺序去重。")
    include_systems: bool = Field(True, description="展开关联系统。全系统场景请用 mcp_list_audit_systems 查询。")
    include_tables: bool = Field(True, description="展开关联的非日志数据表。")
    include_strategies: bool = Field(True, description="展开有效策略，排除内置和已删除策略。")
    include_members: bool = Field(False, description="展开场景使用者名单。默认仅提供管理员名单和使用者人数。")

    @field_validator("scene_ids")
    @classmethod
    def validate_scene_ids(cls, value):
        check_limit(len(value), "MCP_SCENE_MAX_BATCH_SIZE")
        return list(dict.fromkeys(value))


class AuditSceneSummary(BaseModel):
    scene_id: int
    name: str
    description: str
    status: Literal[SceneStatus.ENABLED] = Field(description="只返回 enabled（启用）场景。")
    status_label: str
    my_roles: list[Literal[SceneRole.MANAGER, SceneRole.USER, "platform_admin"]] = Field(
        description="IAM 授权角色，manager 为场景管理员，user 为使用者，platform_admin 为平台管理员。"
    )
    is_all_systems: bool
    system_count: int = Field(description="全系统场景统计已接入系统数量，其他场景统计绑定系统数量。")
    table_count: int
    strategy_count: int
    active_risk_count: int = Field(description="按场景绑定策略统计，具体口径见 active_risk_count_basis。")
    active_risk_count_basis: str = f"按场景绑定有效策略汇总的近 {SCENE_RISK_COUNT_DEFAULT_MONTHS} 个月活跃风险数，与产品场景详情页一致。"


class AuditSceneSystem(BaseModel):
    system_id: str
    system_name: str
    audit_status: str | None = Field(description="系统接入状态，系统元数据缺失时为空。")


class AuditSceneTable(BaseModel):
    table_id: str


class AuditSceneStrategy(BaseModel):
    strategy_id: int
    strategy_name: str


class AuditSceneDetail(AuditSceneSummary):
    managers: list[str]
    user_count: int
    users: list[str] | None = Field(description="未请求成员明细时为 null。")
    systems: list[AuditSceneSystem] | None = Field(description="未展开时为 null，全系统场景不列出占位记录。")
    systems_hint: str | None
    tables: list[AuditSceneTable] | None = Field(description="未展开时为 null。")
    strategies: list[AuditSceneStrategy] | None = Field(description="未展开时为 null。")


class ListAuditScenesResponse(BaseModel):
    scenes: list[AuditSceneSummary]
    total: int
    page: int
    page_size: int
    has_more: bool


class GetAuditSceneDetailsResponse(BaseModel):
    items: list[AuditSceneDetail]
    missing_or_unauthorized_scene_ids: list[int] = Field(description="不存在、已停用或无权访问的场景 ID。")
    requested_count: int = Field(description="去重后的请求场景数。")
    returned_count: int
