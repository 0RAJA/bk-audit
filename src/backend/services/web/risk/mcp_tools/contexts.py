# -*- coding: utf-8 -*-
"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸智云 - 审计中心 (BlueKing - Audit Center) available.
Copyright (C) 2023 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the
specific language governing permissions and limitations under the License.
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from collections import defaultdict
from typing import Any

from django.utils.translation import gettext
from pydantic import BaseModel, Field, StrictBool

from services.web.risk.constants import RAW_EVENT_ID_REMARK, EventMappingFields
from services.web.risk.mcp_tools.base import (
    RiskBatchRequest,
    RiskBatchResponse,
    load_strategies,
)
from services.web.risk.models import Risk
from services.web.scene.filters import filter_drill_tools_by_scene
from services.web.strategy_v2.serializers import merge_select_field_type


class GetRiskStrategyContextsRequest(RiskBatchRequest):
    include_enum_mappings: StrictBool = Field(True, description="是否返回字段枚举映射")
    enum_mapping_limit: int = Field(50, strict=True, ge=0, description="每个字段最多返回的映射条数，0 表示全部")
    include_hidden_fields: StrictBool = Field(False, description="同时列出策略隐藏字段，下钻工具仍受风险归属场景限制")


class StrategyRef(BaseModel):
    strategy_id: int
    scene_id: int | None = Field(description="风险快照中的归属场景，历史风险可为空")


class EnumMappings(BaseModel):
    collection_id: str | None
    mappings: list[dict[str, Any]]
    truncated: bool


class DrillTool(BaseModel):
    uid: str
    version: int | None


class FieldDrill(BaseModel):
    drill_name: str | None
    tool: DrillTool
    config: list[dict[str, Any]]


class StrategyField(BaseModel):
    field_name: str
    display_name: str
    description: str
    field_type: str | None
    is_show: bool
    drill_config: list[FieldDrill] = Field(description="风险归属场景可见的下钻工具及参数绑定")
    enum_mappings: EnumMappings | None = None


class StrategyContext(StrategyRef):
    strategy_available: bool = Field(description="是否仍可读取策略，包含已软删除的策略")
    strategy_deleted: bool
    strategy_name: str | None
    strategy_type: str | None
    description: str | None
    risk_level: str | None
    risk_hazard: str | None
    risk_guidance: str | None
    event_basic_field_configs: list[StrategyField]
    event_data_field_configs: list[StrategyField]
    event_evidence_field_configs: list[StrategyField]


class GetRiskStrategyContextsResponse(RiskBatchResponse):
    risk_strategy_map: dict[str, StrategyRef] = Field(description="风险 ID 对应的策略和场景")
    strategies: list[StrategyContext] = Field(description="按策略与风险归属场景组合去重的策略口径")


_FIELD_GROUPS = ("event_basic_field_configs", "event_data_field_configs", "event_evidence_field_configs")


def _project_field(field: dict, params: GetRiskStrategyContextsRequest) -> dict:
    result = {
        "field_name": field["field_name"],
        "display_name": field.get("display_name") or field["field_name"],
        "description": field.get("description") or "",
        "field_type": field.get("field_type"),
        "is_show": field.get("is_show", True),
        "drill_config": [
            {
                "drill_name": drill.get("drill_name"),
                "tool": {"uid": drill["tool"]["uid"], "version": drill["tool"].get("version")},
                "config": drill.get("config") or [],
            }
            for drill in field.get("drill_config") or []
            if (drill.get("tool") or {}).get("uid")
        ],
    }
    enum = field.get("enum_mappings")
    if params.include_enum_mappings and enum:
        mappings = enum.get("mappings") or []
        limit = params.enum_mapping_limit or len(mappings)
        result["enum_mappings"] = {
            "collection_id": enum.get("collection_id"),
            "mappings": mappings[:limit],
            "truncated": len(mappings) > limit,
        }
    return result


def get_risk_strategy_contexts(params: GetRiskStrategyContextsRequest, risks: list[Risk]) -> dict:
    strategies = load_strategies(risks)
    refs = {}
    contexts = {}
    scene_fields = defaultdict(list)
    for risk in risks:
        key = (risk.strategy_id, risk.scene_id)
        refs[risk.risk_id] = {"strategy_id": risk.strategy_id, "scene_id": risk.scene_id}
        if key in contexts:
            continue
        strategy = strategies.get(risk.strategy_id)
        context = {
            **refs[risk.risk_id],
            "strategy_available": strategy is not None,
            "strategy_deleted": bool(strategy and strategy.is_deleted),
            **{
                name: getattr(strategy, name, None)
                for name in (
                    "strategy_name",
                    "strategy_type",
                    "description",
                    "risk_level",
                    "risk_hazard",
                    "risk_guidance",
                )
            },
            **{group: [] for group in _FIELD_GROUPS},
        }
        contexts[key] = context
        for group in _FIELD_GROUPS:
            fields = [
                dict(field)
                for field in getattr(strategy, group, None) or []
                if field.get("field_name") and (params.include_hidden_fields or field.get("is_show", True))
            ]
            if group == "event_basic_field_configs":
                for field in fields:
                    field["display_name"] = gettext(field.get("display_name") or field["field_name"])
                    if field["field_name"] == EventMappingFields.RAW_EVENT_ID.field_name:
                        field["description"] = str(RAW_EVENT_ID_REMARK)
            elif group == "event_data_field_configs":
                # 查询字段类型优先，旧策略没有 select 配置时保留字段自身的类型。
                typed = merge_select_field_type(strategy, [field.copy() for field in fields])
                for field, merged in zip(fields, typed, strict=True):
                    field["field_type"] = merged.get("field_type") or field.get("field_type")
            scene_fields[risk.scene_id].extend((context[group], field) for field in fields)

    # 同场景合并一次可见性过滤；该 helper 保留字段及顺序，只裁剪每个字段内的下钻工具。
    for scene_id, entries in scene_fields.items():
        filtered = filter_drill_tools_by_scene([field for _, field in entries], scene_id)
        for (target, _), field in zip(entries, filtered, strict=True):
            target.append(_project_field(field, params))
    return {"risk_strategy_map": refs, "strategies": list(contexts.values())}
