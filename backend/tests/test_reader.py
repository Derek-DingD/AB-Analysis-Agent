import pandas as pd
from unittest.mock import patch
from app.data.input.reader import load_data

def test_load_data_csv_standard(tmp_path):
    # Create a fake standard CSV
    test_csv = tmp_path / "test.csv"
    test_csv.write_text("Dimension,Segment,A_实验人数\nApp,User,100")
    
    with patch("app.data.input.reader._get_cache_dir", return_value=tmp_path):
        with patch("app.data.input.reader._generate_schema_with_llm", return_value={"is_irregular": False}):
            df = load_data(str(test_csv))
            assert not df.empty
            assert len(df) == 1
            assert "A_实验人数" in df.columns

def test_load_data_excel_irregular(tmp_path):
    # Testing the fallback/irregular parsing is hard without a real excel file,
    # so we mock pd.read_excel and _apply_schema
    test_xlsx = tmp_path / "test.xlsx"
    test_xlsx.write_bytes(b"dummy") # Just a dummy file
    
    mock_df = pd.DataFrame({"Dimension": ["App"], "A_实验人数": [100]})
    
    with patch("app.data.input.reader.pd.read_excel") as mock_read_excel:
        mock_read_excel.return_value = mock_df
        with patch("app.data.input.reader._get_cache_dir", return_value=tmp_path):
            with patch("app.data.input.reader._generate_schema_with_llm") as mock_llm:
                mock_llm.return_value = {
                    "is_irregular": True,
                    "skip_rows": 0,
                    "dimension_col_idx": 0,
                    "segment_col_idx": None,
                    "group_metrics": {"A": {"实验人数": 1}}
                }
                # Since we mocked pd.read_excel to return mock_df, _apply_schema will use it
                df = load_data(str(test_xlsx))
                assert not df.empty
                # The schema generation should have been called once
                assert mock_llm.call_count == 1

def test_load_data_llm_failure_fallback(tmp_path):
    test_csv = tmp_path / "test_fallback.csv"
    test_csv.write_text("A,B\n1,2")
    
    with patch("app.data.input.reader.pd.read_csv", return_value=pd.DataFrame({"A": [1], "B": [2]})):
        with patch("app.data.input.reader._get_cache_dir", return_value=tmp_path):
            with patch("app.data.input.reader._generate_schema_with_llm", side_effect=Exception("LLM Error")):
                # Should not crash, should return the dataframe via default pandas read
                df = load_data(str(test_csv))
                assert not df.empty
                assert "A" in df.columns
