import pandas as pd
import re
import json
import hashlib
from pathlib import Path
from app.agent.client.client import AIClient

def _get_cache_dir():
    cache_dir = Path(__file__).resolve().parents[3] / ".cache" / "schemas"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir

def _compute_md5(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()

def _generate_schema_with_llm(sample_csv_str):
    system_prompt = """You are a data extraction expert. Given a sample CSV representation of the first 20 rows of an Excel/CSV file, output a JSON schema to parse it into a standard dataframe. 
The standard dataframe should have a 'Dimension' column, a 'Segment' column, and then metrics for each group (e.g. 'A_实验人数', 'B_实验人数'). 

Output JSON with the following structure:
{
  "is_irregular": true/false, // true if the file has complex headers (e.g. A组, B组 spanning columns), false if it's a standard flat table.
  "skip_rows": <int>, // number of rows to skip before actual data starts (data starts at this 0-indexed row number, ensuring all header rows like "维度", "指标" are fully skipped)
  "dimension_col_idx": <int>, // 0-based column index for the primary dimension (usually 0)
  "segment_col_idx": <int>, // 0-based column index for the secondary dimension or segment (usually 1). null if not present.
  "group_metrics": {
    "A": { // group name
      "实验人数": 2, // metric name mapped to 0-based column index
      "点击率": 3
    },
    "B": {
      "实验人数": 4,
      "点击率": 5
    }
  }
}

If 'is_irregular' is false, you can set the other fields to null or empty.
IMPORTANT: Only output raw JSON, no markdown formatting. Do not wrap in ```json ... ``` blocks. Return strictly parsable JSON.
"""
    client = AIClient()
    response = client.call_ai(system_prompt, f"Sample CSV:\n{sample_csv_str}", response_format="json")
    
    # Clean up response in case it contains markdown formatting
    response = response.strip()
    if response.startswith("```json"):
        response = response[7:]
    if response.startswith("```"):
        response = response[3:]
    if response.endswith("```"):
        response = response[:-3]
    
    return json.loads(response.strip())

def load_data(file_path):
    """
    智能加载数据，支持标准格式和不规则的报表格式。
    返回一个标准化的 DataFrame，包含 Dimension, Segment 和各指标列。
    """
    try:
        suffix = Path(str(file_path)).suffix.lower()

        if suffix not in {".xlsx", ".xls", ".csv"}:
            return pd.DataFrame()

        # 读取前20行来探测结构，并生成样本供LLM使用
        if suffix == ".csv":
            df_preview = pd.read_csv(file_path, header=None, nrows=20)
        else:
            df_preview = pd.read_excel(file_path, header=None, nrows=20)
            
        sample_csv_str = df_preview.to_csv(index=False, header=False)
        cache_key = f"schema_cache_{_compute_md5(sample_csv_str)}"
        cache_file = _get_cache_dir() / f"{cache_key}.json"

        schema = None
        if cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    schema = json.load(f)
            except Exception as e:
                print(f"读取缓存 schema 失败: {e}")

        if not schema:
            print("未找到缓存 schema，调用 LLM 进行模式识别...")
            schema = _generate_schema_with_llm(sample_csv_str)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(schema, f, ensure_ascii=False, indent=2)

        if not schema.get("is_irregular", False):
            if suffix == ".csv":
                return pd.read_csv(file_path)
            return pd.read_excel(file_path)
            
        print("检测到复杂表头结构，使用 Schema 进行动态解析...")
        return _apply_schema(file_path, schema, suffix)
            
    except Exception as e:
        print(f"数据加载或 Schema 解析出错，降级至默认读取: {e}")
        # 降级容错：回退到基础的 Pandas 解析逻辑
        try:
            suffix = Path(str(file_path)).suffix.lower()
            if suffix == ".csv":
                return pd.read_csv(file_path)
            return pd.read_excel(file_path)
        except Exception as fallback_e:
            print(f"默认读取也失败: {fallback_e}")
            return pd.DataFrame()

def _apply_schema(file_path, schema, suffix):
    """根据 LLM 生成的 schema 动态构建标准 DataFrame"""
    if suffix == ".csv":
        df = pd.read_csv(file_path, header=None)
    else:
        df = pd.read_excel(file_path, header=None)
    
    data_start_idx = schema.get("skip_rows", 2)
    dim_idx = schema.get("dimension_col_idx", 0)
    seg_idx = schema.get("segment_col_idx", 1)
    group_metrics = schema.get("group_metrics", {})
    
    if dim_idx is None:
        dim_idx = 0
    
    raw_dims = df.iloc[data_start_idx:, dim_idx].ffill().values if dim_idx is not None else []
    raw_segs = df.iloc[data_start_idx:, seg_idx].values if seg_idx is not None else [None] * len(raw_dims)
    
    new_rows = []
    
    # 遍历每一行
    for i in range(len(raw_dims)):
        original_row_idx = data_start_idx + i
        if original_row_idx >= len(df):
            break
            
        dim = raw_dims[i]
        seg = raw_segs[i]
        
        dim = str(dim).strip() if pd.notna(dim) else ""
        seg = str(seg).strip() if pd.notna(seg) else ""
        
        # 跳过空行或疑似表头的行
        if not dim and not seg:
            continue
        if dim in {"维度", "Dimension", "指标", "Metric"} or seg in {"分段", "Segment"}:
            continue
            
        # 特殊处理 "总计"
        if "总计" in dim and not seg:
            seg = "整体"
            
        row_data = {
            "Dimension": dim,
            "Segment": seg
        }
        
        # 动态提取所有组的数据
        for group_name, metrics_map in group_metrics.items():
            for metric, col_idx in metrics_map.items():
                if col_idx is not None and col_idx < df.shape[1]:
                    val = df.iloc[original_row_idx, col_idx]
                    col_name = f"{group_name}_{metric}"
                    row_data[col_name] = _parse_number(val)
            
        new_rows.append(row_data)
        
    result_df = pd.DataFrame(new_rows)
    
    # 检查是否存在 "总计" 行，如果不存在且有数据，尝试计算
    if not result_df.empty:
        has_total = result_df['Dimension'].astype(str).str.contains('总计').any()
        
        if not has_total:
            # 计算总计
            print("未发现总计行，正在自动计算...")
            numeric_cols = [c for c in result_df.columns if "_" in c and c not in ["Dimension", "Segment"]]
            
            try:
                total_values = None
                if numeric_cols:
                    dim_sums = result_df.groupby(result_df['Dimension'].astype(str))[numeric_cols].sum(numeric_only=True)
                    repeated_partition = False

                    if len(dim_sums) >= 2:
                        denominator_hint_cols = [
                            c for c in numeric_cols
                            if re.search(r"(实验人数|sample|users|总人数|受众人数)", c, flags=re.IGNORECASE)
                        ]
                        check_cols = denominator_hint_cols or numeric_cols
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
                        print("检测到多维分群重复样本，按各维度中位数自动计算总计，避免重复累计。")
                        total_values = dim_sums.median(numeric_only=True)
                    else:
                        total_values = result_df[numeric_cols].sum()

                if total_values is None:
                    total_values = pd.Series(dtype=float)

                total_row = total_values.to_dict()
                total_row['Dimension'] = '总计'
                total_row['Segment'] = '整体'
                
                result_df = pd.concat([pd.DataFrame([total_row]), result_df], ignore_index=True)
            except Exception as e:
                print(f"自动计算总计行失败: {e}")

    return result_df

def _parse_number(val):
    """尝试将值转换为数字，失败返回 0"""
    if pd.isna(val):
        return 0
    if isinstance(val, (int, float)):
        return val
    
    s = str(val).replace(',', '').strip()
    if not s:
        return 0
    
    try:
        if '.' in s:
            return float(s)
        return int(s)
    except Exception:
        return 0
