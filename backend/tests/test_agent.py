import pandas as pd
from app.agent.agent import ABAgent

def test_convert_irregular_metrics():
    agent = ABAgent()
    
    # A DataFrame with no underscores in column names
    df = pd.DataFrame({
        "Dimension": ["总计", "Type1"],
        "Segment": ["整体", "Seg1"],
        "A组曝光量": [1000, 500],
        "B组曝光量": [1100, 600],
        "1000元立减券用来购买iPhone用户数": [100, 50]
    })
    
    res = agent.convert_dataframe_to_structured(df)
    
    # Before the fix, this might return {"error": "无法识别任何指标列 (预期格式: Group_Metric)"}
    # After the fix, it should parse them.
    assert "error" not in res
    assert "total" in res
    
    # B组无数据的情况应该报错（新需求：拒绝空指标组）
    df2 = pd.DataFrame({
        "Dimension": ["总计"],
        "Segment": ["整体"],
        "A_users": [1000],
        "B_users": [0] # 模拟全0或单边数据
    })
    res2 = agent.convert_dataframe_to_structured(df2)
    assert "error" in res2
    assert "请补全数据。检测到 B 组的指标数据缺失或全为0。" in res2["error"]

    # 没有任何指标的情况
    df3 = pd.DataFrame({
        "Dimension": ["总计"],
        "Segment": ["整体"]
    })
    res3 = agent.convert_dataframe_to_structured(df3)
    assert "error" in res3 # 也不应该报错？新需求要求少于2组报错
    assert "请补全数据。检测到组数不足2组。" in res3["error"]
