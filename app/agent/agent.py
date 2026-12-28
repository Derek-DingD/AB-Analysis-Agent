import io
import math
import re
import time
from pathlib import Path

from ..calculation import run_analysis_v2
from ..data.input.ingestion import DataIngestionService
from ..agent import AIClient
from .report import build_report

def save_report_to_archive_and_db(excel_path, report, stats_output, ingestion_meta, engine="legacy"):
    import sqlite3
    import re
    import time
    import sys
    from pathlib import Path

    try:
        # 1. Ensure folders exist
        root_dir = Path(__file__).resolve().parents[2]
        reports_dir = root_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)

        cache_dir = root_dir / ".cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        db_path = cache_dir / "experiment_reports.db"

        # 2. Get clean filenames and timestamp
        raw_name = Path(excel_path).name
        clean_name = re.sub(r"^[0-9a-f]{32}_", "", raw_name)
        clean_base_name = Path(clean_name).stem
        timestamp_str = time.strftime("%Y%m%d_%H%M%S")
        display_time = time.strftime("%Y-%m-%d %H:%M:%S")

        # 3. Create Markdown file
        md_filename = f"{clean_base_name}_{timestamp_str}.md"
        md_path = reports_dir / md_filename

        parsing_mode = ingestion_meta.get("parsing_mode", "legacy_raw") if isinstance(ingestion_meta, dict) else "legacy_raw"

        yaml_header = f"""---
file_name: {clean_name}
generated_at: {display_time}
engine: {engine}
parsing_mode: {parsing_mode}
---

"""
        md_content = f"""{yaml_header}# A/B 测试分析报告

{report}

---

## 附录：原始统计分析数据 (Raw Stats Output)
```text
{stats_output}
```
"""
        md_path.write_text(md_content, encoding="utf-8")
        print(f"💾 已自动生成本地归档日志: reports/{md_filename}")

        # 4. Save to SQLite database
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS experiment_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_name TEXT NOT NULL,
                engine TEXT NOT NULL,
                parsing_mode TEXT NOT NULL,
                report_text TEXT NOT NULL,
                stats_output TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

        cursor.execute("""
            INSERT INTO experiment_results (file_name, engine, parsing_mode, report_text, stats_output)
            VALUES (?, ?, ?, ?, ?)
        """, (clean_name, engine, parsing_mode, report, stats_output))
        conn.commit()
        conn.close()
        print(f"💾 已向实验审计数据库写入分析结果: .cache/experiment_reports.db")
    except Exception as e:
        print(f"⚠️ [Archiver] 归档保存失败: {e}", file=sys.stderr)


class ExperimentPlanDataError(ValueError):
    pass


class ABAgent:
    def __init__(
        self,
        api_key=None,
        model=None,
        api_url=None,
        timeout_seconds=None,
        client=None,
        parsing_policy=None,
        ingestion_service=None,
        experiment_plan=None,
    ):
        """
        初始化 ABAgent。
        """
        self.client = client or AIClient(
            model=model,
            api_url=api_url,
            timeout_seconds=timeout_seconds,
            api_key=api_key,
        )
        self.parsing_policy = parsing_policy
        self.ingestion_service = ingestion_service or DataIngestionService()
        self.experiment_plan = experiment_plan

    def _normalize_group_name(self, group):
        raw = str(group).strip()
        if not raw:
            return raw

        compact = raw.replace("组", "").strip()
        normalized = compact.lower()

        if re.match(r"^a($|[\s_（\(\-])", normalized):
            return "A"
        if re.match(r"^b($|[\s_（\(\-])", normalized):
            return "B"

        if self.experiment_plan:
            return raw

        if "实验" in compact or "测试" in compact:
            return "A"
        if "对照" in compact:
            return "B"

        return compact

    def _normalize_metric_name(self, metric):
        metric = str(metric).strip()
        compact = metric.lower().replace(" ", "")

        keyword_map = {
            "users": ["样本量", "实验人数", "sample_size", "users", "总人数", "受众人数"],
            "views": ["浏览量", "曝光量", "曝光数", "impressions", "views"],
            "call_connected": ["外呼接通数", "外呼接通量", "接通数", "接通量"],
            "clicks": ["点击量", "点击数", "clicks"],
            "conversions": ["转化数", "转化量", "conversions"],
            "orders": ["订单数", "so数", "成交数", "成交量", "办理量"],
            "acs_count": ["acs数", "acs办理量"],
        }
        for std_name, keywords in keyword_map.items():
            for kw in keywords:
                if kw in compact:
                    return std_name

        return metric

    def _convert_df_to_json(self, df):
        """
        将 DataFrame 转换为目标 JSON 格式。
        """
        def _first_named_series(frame, column_name):
            matched = [idx for idx, col in enumerate(frame.columns) if col == column_name]
            if not matched:
                return None
            return frame.iloc[:, matched[0]]

        # 1. 标准化维度列名
        column_mapping = {
            '维度': 'Dimension',
            '分段': 'Segment'
        }
        df = df.rename(columns=column_mapping)
        
        # 确保存在 Dimension 和 Segment 列
        dimension_series = _first_named_series(df, 'Dimension')
        used_dim_col = None
        if dimension_series is None:
            # 尝试查找第一列作为 Dimension
            if len(df.columns) > 0:
                used_dim_col = df.columns[0]
                df['Dimension'] = df.iloc[:, 0]
            else:
                df['Dimension'] = 'Overall'
            dimension_series = _first_named_series(df, 'Dimension')
            
        segment_series = _first_named_series(df, 'Segment')
        used_seg_col = None
        if segment_series is None:
            # 尝试查找第二列作为 Segment
            # 注意 df.shape[1] 包含了刚刚可能增加的 'Dimension'
            # 所以原来的第二列现在可能是 df.columns[1] 如果 df.shape[1] > 2
            original_cols_count = df.shape[1] - (1 if used_dim_col is not None else 0)
            if original_cols_count > 1:
                used_seg_col = df.columns[1]
                df['Segment'] = df.iloc[:, 1]
            else:
                df['Segment'] = 'Overall'
            segment_series = _first_named_series(df, 'Segment')
   

        # 2. 识别分组和指标
        # 假设列名格式为 "{Group}_{Metric}"
        structured_data = {
            "total": {},
            "segments": {}
        }
        
        # 识别所有指标列
        metric_cols = []
        for col in df.columns:
            if col in ['Dimension', 'Segment']:
                continue
            
            # 尝试解析 Group 和 Metric
            # 优先匹配 "Group_Metric" 格式
            match = re.match(r"^([^_]+)_(.+)$", col)
            if match:
                group = match.group(1)
                metric = match.group(2)
            else:
                # 尝试从非下划线格式中提取组名，例如 "A组曝光量"
                group_match = re.match(r"^(A组|B组|实验组|对照组|实验|对照)(.+)$", col, re.IGNORECASE)
                if group_match:
                    group = group_match.group(1)
                    metric = group_match.group(2)
                else:
                    # 如果仍然无法提取，我们检查它是否是原始的维度或分段列
                    if col in [used_dim_col, used_seg_col]:
                        continue  # 它是原始的维度或分段列，且不具有任何指标的命名特征，因此跳过它，防止被错误识别为 A 组指标
                    
                    # 否则默认分到 "A" 组，避免丢弃数据
                    group = "A"
                    metric = col
                    
            group = self._normalize_group_name(group)
            std_metric = self._normalize_metric_name(metric)
            
            metric_cols.append({
                "col": col,
                "group": group,
                "metric": std_metric
            })

        # 即使没有识别到任何指标列，也返回空结构，不再强硬抛错
        # 以防止 B 组空缺或非标准表导致下游报错
        # 实际如果是完全空指标，返回 {"total": {}, "segments": {}} 也能顺利通过组装层

        # 3. 填充数据
        # 查找总计行
        total_mask = dimension_series.astype(str).str.contains(r'总计|Total|Overall', case=False, na=False)
        total_rows = df[total_mask]
        
        if not total_rows.empty:
            total_row = total_rows.iloc[0]
        else:
            non_total_df = df[~total_mask]
            numeric_metric_cols = [item["col"] for item in metric_cols if item["col"] in non_total_df.columns]

            # 注意：如果数据本身就是 aggregated 的（只有一行），那这行就是 total
            if len(df) == 1:
                total_row = df.iloc[0]
            else:
                # 对“按多个维度重复分层”的报表，直接全表求和会重复累计样本。
                # 当检测到各维度分母总量近似一致时，使用“按维度汇总后的中位数”估算总计。
                repeated_partition = False
                if numeric_metric_cols:
                    try:
                        dim_sums = non_total_df.groupby(non_total_df["Dimension"].astype(str))[numeric_metric_cols].sum(numeric_only=True)
                        if len(dim_sums) >= 2:
                            denominator_hint_cols = [
                                c for c in numeric_metric_cols
                                if re.search(r"(实验人数|sample|users|总人数|受众人数)", c, flags=re.IGNORECASE)
                            ]
                            check_cols = denominator_hint_cols or numeric_metric_cols
                            for col in check_cols:
                                vals = dim_sums[col].dropna()
                                if len(vals) < 2:
                                    continue
                                mean_v = float(vals.mean())
                                if mean_v <= 0:
                                    continue
                                spread_ratio = (float(vals.max()) - float(vals.min())) / mean_v
                                if spread_ratio <= 0.10:
                                    repeated_partition = True
                                    break

                            if repeated_partition:
                                print("检测到多维分群重复样本，按各维度中位数估算总计，避免重复累计。")
                                total_row = dim_sums.median(numeric_only=True)
                            else:
                                total_row = non_total_df.sum(numeric_only=True)
                        else:
                            total_row = non_total_df.sum(numeric_only=True)
                    except Exception:
                        total_row = non_total_df.sum(numeric_only=True)
                else:
                    total_row = non_total_df.sum(numeric_only=True)
        
        # 构建 total 节点
        for item in metric_cols:
            group = item['group']
            metric = item['metric']
            col = item['col']
            
            if group not in structured_data["total"]:
                structured_data["total"][group] = {}
            
            val = total_row.get(col, 0)
            structured_data["total"][group][metric] = self._safe_number(val)

        # 构建 segments 节点
        # 遍历所有非总计行
        data_rows = df[~total_mask]
        
        for idx, row in data_rows.iterrows():
            dim = str(dimension_series.loc[idx]) if idx in dimension_series.index else str(row.get('Dimension', ''))
            seg = str(segment_series.loc[idx]) if idx in segment_series.index else str(row.get('Segment', ''))
            
            if dim not in structured_data["segments"]:
                structured_data["segments"][dim] = {}
            
            if seg not in structured_data["segments"][dim]:
                structured_data["segments"][dim][seg] = {}
                
            for item in metric_cols:
                group = item['group']
                metric = item['metric']
                col = item['col']
                
                if group not in structured_data["segments"][dim][seg]:
                    structured_data["segments"][dim][seg][group] = {}
                
                val = row.get(col, 0)
                structured_data["segments"][dim][seg][group][metric] = self._safe_number(val)

        # 4. Validation
        total_node = structured_data.get("total", {})
        
        # Check if we have at least 2 groups
        if len(total_node) < 2:
            return {"error": "请补全数据。检测到组数不足2组。"}
            
        # Check if any group has missing or all-zero metrics
        for group, metrics in total_node.items():
            if not metrics or all(v == 0 for v in metrics.values()):
                return {"error": f"请补全数据。检测到 {group} 组的指标数据缺失或全为0。"}

        return structured_data

    def _safe_number(self, val):
        try:
            fval = float(val)
            if math.isnan(fval):
                return 0
            return int(val) if fval.is_integer() else fval
        except Exception:
            return 0

    def convert_dataframe_to_structured(self, df):
        """
        Public API for dataframe -> structured payload conversion.
        """
        return self._convert_df_to_json(df)

    def run(self, excel_path):
        """
        执行完整的 A/B 测试分析流程。
        :param excel_path: Excel 数据文件路径
        :return: 最终的 AI 分析报告
        """
        result = self.run_with_artifacts(excel_path)
        return result["report"]

    def collect_statistics(self, structured_data):
        output = io.StringIO()
        rows = []
        plan = self.experiment_plan
        control_group = plan["control_group"] if plan else None
        if plan and set(structured_data.get("total") or {}) != {"A", "B"}:
            raise ExperimentPlanDataError(f"此方案只接受标明 A 组和 B 组的结果数据。{control_group} 组为对照组。")
        run_analysis_v2(structured_data, rows=rows, output=output, control_group=control_group)
        if plan:
            target = re.sub(r"\s+", "", plan["primary_metric"]).casefold()
            matching = next((row for row in rows if row.dimension is None
                             and re.sub(r"\s+", "", row.cells[1]).casefold() == target), None)
            if not matching:
                raise ExperimentPlanDataError(f"结果文件中找不到确认方案的主指标「{plan['primary_metric']}」。")
            if matching.cells[-1] == "数据不足":
                raise ExperimentPlanDataError("主指标的 A/B 组数据不足，请核对两组分子和分母后重试。")
        return output.getvalue(), rows

    def run_stats_analysis(self, structured_data):
        """Return the statistics text used by existing CLI and chat paths."""
        return self.collect_statistics(structured_data)[0]

    def generate_report(self, rows, pdf_text=None, *, feedback="", quality=None):
        return build_report(self.client, rows, pdf_text=pdf_text, feedback=feedback, quality=quality)

    def run_with_artifacts(self, excel_path, pdf_text=None):
        """
        执行完整分析流程，并返回报告与统计明细，供后续对话复盘使用。
        :param excel_path: Excel 数据文件路径
        :return: {"report": str, "stats_output": str, "generated_at": int}
        """
        print(f"🚀 启动 AI 自动化 A/B 测试分析流程 (文件: {excel_path})...")
        
        # 1. 读取 Excel 数据并标准化
        print("\n📂 正在读取和解析 Excel 数据 (规则模式)...")
        ingestion_meta = {}
        try:
            ingestion = self.ingestion_service.ingest(
                excel_path,
                source_name=str(excel_path),
                policy=self.parsing_policy,
            )
            df = ingestion.dataframe
            ingestion_meta = ingestion.meta.model_dump() if hasattr(ingestion.meta, "model_dump") else ingestion.meta.dict()
            if df.empty:
                return {
                    "report": "读取 Excel 失败或文件为空",
                    "stats_output": "",
                    "generated_at": int(time.time()),
                    "ingestion_meta": ingestion_meta,
                }
                
            structured_data = self.convert_dataframe_to_structured(df)
            
            if "error" in structured_data:
                return {
                    "report": f"数据解析失败: {structured_data['error']}",
                    "stats_output": "",
                    "generated_at": int(time.time()),
                    "ingestion_meta": ingestion_meta,
                }
                
            print("✅ 数据结构化提取成功")
            # print(json.dumps(structured_data, indent=2, ensure_ascii=False)[:500] + "...")
            
        except Exception as e:
            return {
                "report": f"处理数据时发生错误: {e}",
                "stats_output": "",
                "generated_at": int(time.time()),
                "ingestion_meta": ingestion_meta,
            }

        # 2. 运行现有的分析逻辑
        print("\n📊 正在运行统计分析 (动态指标)...")
        
        analysis_output, rows = self.collect_statistics(structured_data)
        
        # 恢复标准输出并打印结果供用户查看
        print(analysis_output)
        
        # 3. AI: 结果解读与报告生成
        final_report = self.generate_report(rows, pdf_text=pdf_text)
        
        print("\n" + "="*50)
        print("📑 实验分析报告")
        print("="*50)
        print(final_report)
        print("="*50)
        
        # 自动落盘归档与写入审计数据库
        save_report_to_archive_and_db(
            excel_path=excel_path,
            report=final_report,
            stats_output=analysis_output,
            ingestion_meta=ingestion_meta,
            engine="legacy"
        )

        return {
            "report": final_report,
            "stats_output": analysis_output,
            "generated_at": int(time.time()),
            "ingestion_meta": ingestion_meta,
        }
