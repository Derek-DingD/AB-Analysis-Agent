from functools import partial
from typing import NamedTuple

import numpy as np
from statsmodels.stats.proportion import proportions_ztest
import matplotlib.pyplot as plt
import seaborn as sns
import warnings

warnings.filterwarnings('ignore')
# 设置绘图样式
sns.set(style='whitegrid', font='Heiti TC') # 使用支持中文的字体
plt.rcParams['font.sans-serif'] = ['Heiti TC']
plt.rcParams['axes.unicode_minus'] = False

class StatRow(NamedTuple):
    treatment: str
    control: str
    dimension: str | None
    cells: tuple[str, ...]
    small_count_adjusted: bool


def run_proportion_z_test(success_a, total_a, success_b, total_b, metric_name, segment_name, has_a=True, has_b=True, group_a_name="A", group_b_name="B", *, rows=None, dimension=None, output=None):
    """
    执行双样本比例Z检验（支持数据空缺拦截与多分组表示）。
    """
    def emit(group_a, group_b, absolute, relative, p_value, decision, adjusted=False):
        cells = tuple(str(cell).strip() for cell in
                      (segment_name, metric_name, group_a, group_b, absolute, relative, p_value, decision))
        widths = (25, 20, 25, 24, 11, 10, 10, 10)
        print("| " + " | ".join(f"{cell:<{width}}" for cell, width in zip(cells, widths)) + " |", file=output)
        if rows is not None:
            rows.append(StatRow(group_a_name, group_b_name, dimension, cells, adjusted))

    if not has_a or not has_b:
        group_a_str = "数据不足" if not has_a else f"{success_a}/{total_a}"
        if has_a and total_a and total_a > 0:
            rate_a = (success_a or 0) / total_a
            group_a_str = f"{rate_a*100:8.4f}% ({success_a}/{total_a})"
            
        group_b_str = "数据不足" if not has_b else f"{success_b}/{total_b}"
        if has_b and total_b and total_b > 0:
            rate_b = (success_b or 0) / total_b
            group_b_str = f"{rate_b*100:8.4f}% ({success_b}/{total_b})"
            
        emit(group_a_str, group_b_str, "-", "-", "-", "数据不足")
        return None

    if total_a is None or total_b is None or total_a == 0 or total_b == 0:
        group_a_str = "0.0000% (0/0)" if not total_a else f"{(success_a/total_a)*100:8.4f}% ({success_a}/{total_a})"
        group_b_str = "0.0000% (0/0)" if not total_b else f"{(success_b/total_b)*100:8.4f}% ({success_b}/{total_b})"
        emit(group_a_str, group_b_str, "-", "-", "-", "数据不足")
        return None

    note_a, note_b = "", ""
    
    adj_success_a = success_a
    if success_a < 5:
        adj_success_a = 5
        note_a = "*"

    adj_success_b = success_b
    if success_b < 5:
        adj_success_b = 5
        note_b = "*"

    adj_success_a = min(adj_success_a, total_a)
    adj_success_b = min(adj_success_b, total_b)

    rate_a = adj_success_a / total_a # Treatment Rate (A)
    rate_b = adj_success_b / total_b # Control Rate (B)
    
    count = np.array([adj_success_a, adj_success_b])
    nobs = np.array([total_a, total_b])
    
    try:
        z_stat, p_value = proportions_ztest(count, nobs, alternative='two-sided')
    except ValueError:
        p_value = 1.0
            
    abs_lift = rate_a - rate_b
    rel_lift = (rate_a / rate_b - 1) * 100 if rate_b > 0 else float('inf')
    
    group_a_str = f"{rate_a*100:8.4f}% ({success_a}{note_a}/{total_a})"
    group_b_str = f"{rate_b*100:8.4f}% ({success_b}{note_b}/{total_b})"

    emit(group_a_str, group_b_str, f"{abs_lift*100:.4f}pp", f"{rel_lift:.2f}%",
         f"{p_value:.6f}", "✅ 显著" if p_value < 0.05 else "❌ 不显著", bool(note_a or note_b))

    if note_a or note_b:
        print(f"| {' ':<25} | {'(*注: 转化数<5,按5计算)':<118} |", file=output)

    return {"segment": segment_name, "metric": metric_name, "rate_a": rate_a, "rate_b": rate_b, "p_value": p_value, "significant": p_value < 0.05}

def print_header(title, *, output=None):
    print("\n" + "="*150, f"📊 {title}", "="*150, sep="\n", file=output)


def print_table_header(group_a_name="Group A (A)", group_b_name="Group B (B)", *, output=None):
    print("-" * 150, file=output)
    print(f"| {'Segment':<25} | {'Metric':<20} | {f'{group_a_name} Rate':<25} | {f'{group_b_name} Rate':<24} | {'Abs. Lift':<11} | {'Rel. Lift':<10} | {'P-Value':<10} | {'Result':<10} |", file=output)
    print("-" * 150, file=output)


def run_analysis_v2(data, *, rows=None, output=None, control_group=None):
    """
    执行完整的A/B测试分析流程（动态多指标、多分组、对称校验版）。
    :param data: JSON对象，包含提取后的数据
    """
    write = partial(print, file=output)
    write_header = partial(print_header, output=output)
    write_table_header = partial(print_table_header, output=output)
    write("STEP 1: 解析数据结构...")
    
    if not data or not data.get("total", {}):
        write("❌ 数据结构无效。")
        return

    # 1. 自动发现指标与对比组
    total_data = data.get("total", {})
    group_names = list(total_data.keys())
    if len(group_names) < 2:
        write("❌ 有效分组不足（至少需要两组）。")
        return

    # 自动识别对照组 Control Group
    control_group_name = control_group or next(
        (name for name in ("B", "Control", "对照组", "对照", "对照-B") if name in group_names), None
    )
    if not control_group_name:
        for g in group_names:
            if "control" in g.lower() or "对照" in g:
                control_group_name = g
                break
    if not control_group_name:
        control_group_name = group_names[1] if len(group_names) > 1 else group_names[0]

    treatment_group_names = [g for g in group_names if g != control_group_name]

    write(f"✅ 自动检测到对照组: {control_group_name}")
    write(f"✅ 自动检测到实验组: {treatment_group_names}")

    # 以对照组的数据进行分母与指标挖掘
    total_data_control = total_data.get(control_group_name, {})
    
    # 寻找分母键 (通常是 users, sample_size, samples, views 等)
    denominator_candidates = ["users", "sample_size", "samples", "views", "sessions", "total"]
    denominator_key = None
    for cand in denominator_candidates:
        if cand in total_data_control:
            denominator_key = cand
            break
            
    if not denominator_key:
        for cand in denominator_candidates:
            for g_name in group_names:
                if cand in total_data.get(g_name, {}):
                    denominator_key = cand
                    break
            if denominator_key:
                break

    if not denominator_key:
        numeric_candidates = [
            (k, v) for k, v in total_data_control.items()
            if isinstance(v, (int, float)) and v > 0
        ]
        if not numeric_candidates:
            write("⚠️ 警告: 无法识别任何可用数值字段作为分母。")
            return
        denominator_key = max(numeric_candidates, key=lambda x: x[1])[0]

    write(f"✅ 识别到分母字段: {denominator_key}")

    # 寻找分子键 (所有其他数值字段)
    all_keys = set()
    for g_name in group_names:
        for k, v in total_data.get(g_name, {}).items():
            if k != denominator_key and isinstance(v, (int, float)):
                all_keys.add(k)
    numerator_keys = sorted(list(all_keys))
    
    write(f"✅ 识别到分子字段(指标): {numerator_keys}")

    # 2. 构建指标配置
    metrics_config = []
    for num_key in numerator_keys:
        # 默认配置
        metric_conf = {"name": f"{num_key}率", "success": num_key, "total": denominator_key}
        
        # 特殊指标映射
        if num_key == "clicks" and "views" in total_data_control:
            metric_conf = {"name": "点击率(CTR)", "success": "clicks", "total": "views"}
        elif num_key == "views":
             metric_conf = {"name": "浏览率", "success": "views", "total": denominator_key}
        elif num_key == "call_connected":
             metric_conf = {"name": "CVR外呼接通率", "success": "call_connected", "total": denominator_key}
        elif num_key == "orders":
             metric_conf = {"name": "总SO转化率", "success": "orders", "total": denominator_key}
             
        metrics_config.append(metric_conf)

    # 3. 遍历每一个实验组与对照组进行成对分析
    for treat_name in treatment_group_names:
        write_header(f"实验分组对比: {treat_name} (实验组) vs {control_group_name} (对照组)")
        
        total_data_treat = total_data.get(treat_name, {})
        
        for metric in metrics_config:
            metric_name, success_key, total_key = metric["name"], metric["success"], metric["total"]
            
            # 对称性防错校验：检查当前指标在两组中是否都存在非空数据
            has_treat = success_key in total_data_treat and total_key in total_data_treat and total_data_treat.get(success_key) is not None
            has_control = success_key in total_data_control and total_key in total_data_control and total_data_control.get(success_key) is not None

            write_header(f"【实验指标分析】{metric_name} ({treat_name} vs {control_group_name})")
            
            write("--- 总体效果 (ATE) ---")
            write_table_header(group_a_name=f"{treat_name}组", group_b_name=f"{control_group_name}组")
            
            run_proportion_z_test(
                success_a=total_data_treat.get(success_key) if has_treat else None, 
                total_a=total_data_treat.get(total_key) if has_treat else None,
                success_b=total_data_control.get(success_key) if has_control else None, 
                total_b=total_data_control.get(total_key) if has_control else None,
                metric_name=metric_name, segment_name="总计",
                has_a=has_treat, has_b=has_control,
                group_a_name=treat_name, group_b_name=control_group_name, rows=rows, output=output
            )
            write("-" * 150)

            write("\n--- 细分人群效果 (CATE) ---")
            if "segments" in data:
                for dimension, segments in data["segments"].items():
                    # 预检查该维度下是否有任何数据
                    has_valid_data = False
                    for seg_data in segments.values():
                        if seg_data.get(treat_name) or seg_data.get(control_group_name):
                            has_valid_data = True
                            break
                    
                    if not has_valid_data:
                        continue

                    write(f"\n--- 维度: {dimension} ---")
                    write_table_header(group_a_name=f"{treat_name}组", group_b_name=f"{control_group_name}组")
                    
                    for segment_name, seg_data in segments.items():
                        seg_data_treat = seg_data.get(treat_name, {})
                        seg_data_control = seg_data.get(control_group_name, {})
                        
                        has_seg_treat = success_key in seg_data_treat and total_key in seg_data_treat and seg_data_treat.get(success_key) is not None
                        has_seg_control = success_key in seg_data_control and total_key in seg_data_control and seg_data_control.get(success_key) is not None
                        
                        if not seg_data_treat and not seg_data_control:
                            continue
                            
                        run_proportion_z_test(
                            success_a=seg_data_treat.get(success_key) if has_seg_treat else None, 
                            total_a=seg_data_treat.get(total_key) if has_seg_treat else None,
                            success_b=seg_data_control.get(success_key) if has_seg_control else None, 
                            total_b=seg_data_control.get(total_key) if has_seg_control else None,
                            metric_name=metric_name, segment_name=segment_name,
                            has_a=has_seg_treat, has_b=has_seg_control,
                            group_a_name=treat_name, group_b_name=control_group_name,
                            rows=rows, dimension=dimension, output=output
                        )
                    write("-" * 150)

    write("\n\n✅ 分析完成。")
