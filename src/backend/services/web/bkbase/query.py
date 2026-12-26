"""统一同步查询入口。

Query协议不随BKBASE_API_VERSION切换，复用已有V3 Resource及可配置action。
保留SQL、COUNT、批量顺序和调试地址；BKBase内部转发V4，失败直接传播。
"""
import json
import re
from time import perf_counter

from bk_resource import api
from blueapps.utils.logger import logger
from opentelemetry.instrumentation.utils import suppress_instrumentation
from requests.exceptions import Timeout

# 只采集路由特征，不保存 SQL，也不对用户 SQL 做解析、校验或改写。
_SQL_NOISE = re.compile(r"""'(?:''|\\.|[^'\\])*'|"(?:""|\\.|[^"\\])*"|--[^\n]*|/\*.*?\*/""", re.S)
_TABLE = re.compile(r"\b(?:FROM|JOIN)\s+([\w.]+)", re.I)
_THEDATE = re.compile(r"\bthedate\s*(?:[=<>]|BETWEEN\b|IN\s*\()", re.I)


def _query_info(params, response):
    sql = _SQL_NOISE.sub(" ", params.get("sql") or "").replace("`", "")
    suffixes = set()
    for table in _TABLE.findall(sql):
        suffix = table.lower().rpartition(".")[2] if "." in table else ""
        suffixes.add(suffix if suffix in {"doris", "es", "hdfs"} else "bare")
    rows = response.get("list") if isinstance(response, dict) else None
    return {
        "prefer_storage": params.get("prefer_storage"),
        "table_suffixes": sorted(suffixes),
        "has_thedate_pruning": bool(_THEDATE.search(sql)),
        "rows": len(rows) if isinstance(rows, list) else None,
    }


def _is_timeout(error):
    # bk_resource 将底层请求异常包装为 APIRequestError，网关超时则直接携带状态码。
    return (
        isinstance(error, (TimeoutError, Timeout))
        or isinstance(getattr(error, "__cause__", None), (TimeoutError, Timeout))
        or getattr(error, "status_code", None) in (408, 504)
    )


def _execute(scene, requests, execute, *, bulk=False):
    started = perf_counter()
    result = error = None
    try:
        result = execute()
        return result
    except Exception as exc:
        error = exc
        raise
    finally:
        # 观测失败不能覆盖 SDK 的响应或原始异常。耗时仅统计实际调用，批量请求共用一个耗时。
        try:
            responses = result if bulk else [result]
            event = {
                "scene": scene,
                "took_ms": round((perf_counter() - started) * 1000, 2),
                "error": type(error).__name__ if error else None,
                "timeout": _is_timeout(error),
                "queries": [
                    _query_info(params, responses[i] if responses and i < len(responses) else None)
                    for i, params in enumerate(requests)
                ],
            }
            logger.info("[BKBaseQuery] %s", json.dumps(event, ensure_ascii=False))
        except Exception:  # NOCC:broad-except(观测与业务查询隔离)
            logger.warning("[BKBaseQuery] observation failed")


def _resource(debug=False, safe=False):
    service = api.bk_base
    if safe and not debug:
        return service.safe_query_sync
    return service.debug_query_sync if debug else service.query_sync


def query_sync(
    sql, *, prefer_storage=None, debug=False, safe=False, collect_data=True, request_timeout=None, scene: str = ""
):
    """查询已构造SQL，不改变业务COUNT和分页语义。"""
    params = {"sql": sql}
    if prefer_storage is not None:
        params["prefer_storage"] = prefer_storage
    if request_timeout is not None:
        params["request_timeout"] = request_timeout

    def execute():
        if collect_data:
            return _resource(debug, safe)(**params)
        # 可能含身份值，跳过 SDK 请求记录、SafeQuerySync 的 SQL 日志和链路采集。
        with suppress_instrumentation():
            return _resource(debug).request(params)

    return _execute(scene, [params], execute)


def query_sync_bulk(requests, *, debug=False, safe=False, scene: str = ""):
    """复用 SDK 有序批量查询；日志工具保留 V3 SafeQuerySync 诊断行为。"""
    return _execute(scene, requests, lambda: _resource(debug, safe).bulk_request(requests), bulk=True)
