from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.agent.agent import ABAgent
from app.agent.client.client import ModelAPIError
from app.pipeline.runtime import AgentRuntime, GraphPersistenceError
from app.pipeline.validation import AnalysisDataError

CSV = "Dimension,Segment,A_users,B_users,A_orders,B_orders\n总计,整体,100,100,20,10\n平台,移动端,50,50,10,5\n"
VALID = "A 组购买率高于 B 组，差异达到统计显著，仍需核对实验执行条件。"


@pytest.fixture
def setup_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr("app.agent.agent.save_report_to_archive_and_db", Mock())
    monkeypatch.setattr("app.pipeline.runtime.time.sleep", lambda _: None)
    monkeypatch.setattr("app.data.input.reader._get_cache_dir", lambda: tmp_path / "cache")
    AgentRuntime._idempotency_cache.clear()

    def create(replies=None, csv=CSV, **options):
        path = tmp_path / "experiment.csv"
        path.write_text(csv)
        client = Mock(model="test-model")
        client.call_ai.side_effect = replies or [VALID]
        agent = ABAgent(client=client, parsing_policy="legacy")
        agent.ingestion_service.ingest = Mock(wraps=agent.ingestion_service.ingest)
        agent.collect_statistics = Mock(wraps=agent.collect_statistics)
        agent.run_with_artifacts = Mock(wraps=agent.run_with_artifacts)
        return AgentRuntime(agent=agent, **options), agent, path

    return create


def test_graph_preserves_successful_legacy_report_and_full_statistics(setup_runtime):
    runtime, agent, path = setup_runtime([VALID, VALID])
    persist = Mock(return_value="saved")
    result = runtime.run_with_artifacts(str(path), persist_callback=persist)
    legacy = agent.run_with_artifacts(str(path))
    assert result["report"] == legacy["report"]
    assert result["stats_output"] == legacy["stats_output"]
    assert result["engine_used"] == "graph" and not result["fallback_used"]
    assert result["validation"]["data"]["passed"]
    assert result["validation"]["report"] == {"passed": True, "attempts": 1, "degraded": False, "issues": []}
    persist.assert_called_once()
    assert persist.call_args.args[0]["report"] == result["report"]


@pytest.mark.parametrize("bad_reply", [
    "总SO转化率达到 99%。",
    "总SO转化率：B 组高于 A 组。",
    "总SO转化率差异不显著。",
    "C 组效果最好。",
    "总SO转化率：A 组为 10%，B 组为 20%。",
    "总SO转化率 p > 0.05。",
    "",
])
def test_report_retry_reuses_statistics_and_sends_feedback(setup_runtime, bad_reply):
    runtime, agent, path = setup_runtime([bad_reply, VALID])
    persist = Mock(return_value="saved")
    result = runtime.run_with_artifacts(str(path), persist_callback=persist)
    assert result["validation"]["report"]["attempts"] == 2
    assert result["validation"]["report"]["passed"]
    assert not result["validation"]["report"]["degraded"]
    assert agent.client.call_ai.call_count == 2
    assert "上一轮解读未通过校验" in agent.client.call_ai.call_args.args[1]
    agent.ingestion_service.ingest.assert_called_once()
    agent.collect_statistics.assert_called_once()
    agent.run_with_artifacts.assert_not_called()
    persist.assert_called_once()
    assert "| 平台 / 移动端 |" in result["report"]


def test_exhausted_retries_keep_local_conclusion_and_every_table(setup_runtime):
    runtime, agent, path = setup_runtime(["购买率 99%。", "购买率 88%。", VALID])
    result = runtime.run_with_artifacts(str(path))
    quality = result["validation"]["report"]
    assert quality["degraded"] and not quality["passed"] and quality["attempts"] == 2
    assert "模型解读未生成或未通过校验" in result["report"]
    assert "购买率 99%" not in result["report"] and "购买率 88%" not in result["report"]
    assert "| 总计 | 总SO转化率 | 20.0000% (20/100) | 10.0000% (10/100) |" in result["report"]
    assert "| 平台 / 移动端 |" in result["report"]
    agent.collect_statistics.assert_called_once()
    agent.run_with_artifacts.assert_not_called()
    # Degraded output must not prevent a later successful model request.
    again = runtime.run_with_artifacts(str(path))
    assert again["validation"]["report"]["passed"] and not again["idempotent_hit"]


def test_temporary_provider_failure_retries_only_report(setup_runtime):
    runtime, agent, path = setup_runtime([
        ModelAPIError("模型响应超时。", retryable=True, error_type="timeout"), VALID,
    ])
    result = runtime.run_with_artifacts(str(path))
    assert result["validation"]["report"]["passed"]
    assert result["validation"]["report"]["attempts"] == 2
    agent.collect_statistics.assert_called_once()
    agent.run_with_artifacts.assert_not_called()


def test_nonretryable_http_error_keeps_legacy_error_behavior(setup_runtime):
    runtime, agent, path = setup_runtime([ModelAPIError("HTTP 401", status_code=401)])
    with pytest.raises(ModelAPIError, match="401"):
        runtime.run_with_artifacts(str(path))
    agent.client.call_ai.assert_called_once()
    agent.run_with_artifacts.assert_not_called()


@pytest.mark.parametrize("csv,error", [
    (CSV.replace(",100,100,20,10", ",100,100,120,10"), "大于分母"),
    (CSV.replace(",100,100,20,10", ",100,100,-1,10"), "非负数"),
    (CSV.replace(",100,100,20,10", ",100,0,20,10"), "分母"),
    (CSV + "总计,整体,100,100,20,10\n", "多条总体"),
    (CSV + "平台,移动端,50,50,10,5\n", "重复分段"),
    ("Dimension,Segment,A_users,B_users\n总计,整体,100,100\n", "可跨组比较"),
])
def test_bad_data_never_falls_back_or_calls_model(setup_runtime, csv, error):
    runtime, agent, path = setup_runtime(csv=csv)
    persist = Mock()
    with pytest.raises(AnalysisDataError, match=error):
        runtime.run_with_artifacts(str(path), persist_callback=persist)
    agent.client.call_ai.assert_not_called()
    agent.collect_statistics.assert_not_called()
    agent.run_with_artifacts.assert_not_called()
    persist.assert_not_called()


def test_missing_secondary_metric_keeps_usable_results_with_warning(setup_runtime):
    csv = CSV.replace("A_orders,B_orders", "A_orders,B_orders,A_clicks").replace(
        "100,100,20,10", "100,100,20,10,30"
    ).replace("50,50,10,5", "50,50,10,5,15")
    runtime, _, path = setup_runtime(csv=csv)
    result = runtime.run_with_artifacts(str(path))
    assert result["validation"]["report"]["passed"]
    assert "数据不足" in result["report"]
    assert result["validation"]["data"]["warnings"]


def test_storage_retry_does_not_repeat_analysis_or_fall_back(setup_runtime):
    runtime, agent, path = setup_runtime()
    persist = Mock(side_effect=[OSError("storage busy"), "saved"])
    result = runtime.run_with_artifacts(str(path), persist_callback=persist)
    assert result["session_id"] == "saved"
    assert persist.call_count == 2
    agent.collect_statistics.assert_called_once()
    agent.client.call_ai.assert_called_once()
    agent.run_with_artifacts.assert_not_called()


def test_persistent_storage_failure_does_not_run_legacy(setup_runtime):
    runtime, agent, path = setup_runtime()
    persist = Mock(side_effect=OSError("storage unavailable"))
    with pytest.raises(GraphPersistenceError):
        runtime.run_with_artifacts(str(path), persist_callback=persist)
    assert persist.call_count == 3
    agent.collect_statistics.assert_called_once()
    agent.client.call_ai.assert_called_once()
    agent.run_with_artifacts.assert_not_called()


def test_graph_initialization_failure_still_allows_legacy_fallback(setup_runtime, monkeypatch):
    runtime, agent, path = setup_runtime()
    monkeypatch.setattr(runtime, "_build_graph", Mock(side_effect=RuntimeError("graph unavailable")))
    result = runtime.run_with_artifacts(str(path))
    assert result["engine_used"] == "legacy" and result["fallback_used"]
    assert "| 总计 | 总SO转化率 |" in result["report"]
    agent.run_with_artifacts.assert_called_once()


@pytest.mark.parametrize("csv,reply", [
    (CSV.replace("20,10", "0,0"), "总体差异不显著，需要继续核对。"),
    (CSV.replace("20,10", "16,15"), "A 组数值上高于 B 组，差异未达到统计显著。"),
    (CSV.replace("A_orders,B_orders", "A_orders,B_orders,A_clicks,B_clicks").replace(
        "100,100,20,10", "100,100,20,10,40,30"
    ).replace("50,50,10,5", "50,50,10,5,20,15"), "各指标应结合业务目标分别解读。"),
])
def test_legacy_parity_for_small_counts_and_multiple_metrics(setup_runtime, csv, reply):
    runtime, agent, path = setup_runtime([reply, reply], csv=csv)
    graph = runtime.run_with_artifacts(str(path))
    legacy = agent.run_with_artifacts(str(path))
    assert graph["validation"]["report"]["passed"]
    assert graph["report"] == legacy["report"]
    assert graph["stats_output"] == legacy["stats_output"]


def test_pdf_quotation_is_checked_as_background_not_as_result(setup_runtime):
    pdf = "实验设计\n购机优惠为 30%，两组统一执行。"
    reply = (
        "【统计结论】\nA 组购买率较高。\n【背景依据】\n「购机优惠为 30%，两组统一执行」\n"
        "【业务解读】\n需要核对优惠执行是否一致。"
    )
    runtime, agent, path = setup_runtime([reply, reply])
    graph = runtime.run_with_artifacts(str(path), pdf_text=pdf)
    legacy = agent.run_with_artifacts(str(path), pdf_text=pdf)
    assert graph["validation"]["report"]["passed"]
    assert graph["report"] == legacy["report"]


def test_cache_separates_background_and_plan_roles(setup_runtime):
    reply = "【统计结论】\n按总体统计比较。\n【背景依据】\n「两组统一采用相同的进店流程」\n【业务解读】\n需要核对门店执行。"
    runtime, agent, path = setup_runtime([VALID, reply, VALID])
    first = runtime.run_with_artifacts(str(path))
    assert first["validation"]["report"]["passed"]
    second = runtime.run_with_artifacts(str(path), pdf_text="实验设计\n两组统一采用相同的进店流程。")
    assert second["validation"]["report"]["passed"] and not second["idempotent_hit"]
    agent.experiment_plan = {"control_group": "A", "primary_metric": "总SO转化率"}
    third = runtime.run_with_artifacts(str(path))
    assert not third["idempotent_hit"]
    assert "### B 组 vs A 组" in third["report"]
    assert agent.collect_statistics.call_count == 3


def test_graph_data_error_maps_to_http_422(setup_runtime, monkeypatch):
    from backend.services.analysis_service import AnalysisService

    _, agent, path = setup_runtime(csv=CSV.replace(",100,100,20,10", ",100,100,120,10"))
    monkeypatch.setattr("backend.services.analysis_service.ABAgent", lambda **_: agent)
    service = AnalysisService(Mock())
    with pytest.raises(HTTPException) as error:
        service.run_analysis(path, engine="graph")
    assert error.value.status_code == 422
    assert "大于分母" in error.value.detail
    agent.client.call_ai.assert_not_called()
    agent.run_with_artifacts.assert_not_called()


def test_nonfinite_p_value_does_not_trigger_legacy_recalculation(setup_runtime):
    runtime, agent, path = setup_runtime(
        ["总SO转化率 p > 0.05。", "两组数值相同，需核对统计适用条件。"],
        csv=CSV.replace("100,100,20,10", "100,100,100,100"),
    )
    result = runtime.run_with_artifacts(str(path))
    assert result["validation"]["report"]["attempts"] == 2
    assert result["validation"]["report"]["passed"]
    agent.collect_statistics.assert_called_once()
    agent.run_with_artifacts.assert_not_called()
