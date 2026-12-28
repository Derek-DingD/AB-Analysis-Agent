import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "app"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from app import ABAgent, AgentRuntime


DEFAULT_FILES = [
    "ab_test_mock_data.xlsx",
    "test_irregular_data.xlsx",
    "abtest_result_aggregated.xlsx",
]


def main():
    parser = argparse.ArgumentParser(description="Run A/B analysis for multiple Excel files.")
    parser.add_argument("files", nargs="*", default=DEFAULT_FILES, help="Excel file paths")
    parser.add_argument(
        "--engine",
        choices=["legacy", "graph"],
        default="legacy",
        help="Execution engine (default: legacy)",
    )
    parser.add_argument(
        "--parsing-policy",
        choices=["legacy", "auto", "strict"],
        default="auto",
        help="Parsing policy for ingestion v2 (default: auto)",
    )
    args = parser.parse_args()

    agent = ABAgent(parsing_policy=args.parsing_policy)
    runtime = AgentRuntime(agent=agent) if args.engine == "graph" else None

    candidates = [f for f in args.files if os.path.exists(f)]
    if not candidates:
        print("❌ No input files found.")
        return

    print(f"🚀 Batch run started: {len(candidates)} file(s)")
    success_count = 0

    for i, file_path in enumerate(candidates, 1):
        print("\n" + "=" * 60)
        print(f"[{i}/{len(candidates)}] {file_path}")
        print("=" * 60)

        start = time.time()
        try:
            if args.engine == "graph":
                result = runtime.run_with_artifacts(file_path)
                report = result.get("report", "")
                ingestion_meta = result.get("ingestion_meta", {})
                print(
                    f"[meta] engine_used={result.get('engine_used')} "
                    f"trace_id={result.get('trace_id')} "
                    f"fallback_used={result.get('fallback_used')} "
                    f"runtime_ms={result.get('runtime_ms')} "
                    f"parsing_mode={ingestion_meta.get('parsing_mode', 'legacy_raw')} "
                    f"quality_flags={ingestion_meta.get('quality_flags', [])}"
                )
            else:
                result = agent.run_with_artifacts(file_path)
                report = result.get("report", "")
                ingestion_meta = result.get("ingestion_meta", {})
                print(
                    f"[meta] engine_used=legacy "
                    f"parsing_mode={ingestion_meta.get('parsing_mode', 'legacy_raw')} "
                    f"quality_flags={ingestion_meta.get('quality_flags', [])}"
                )
            duration = time.time() - start
            ok = bool(report) and "Error" not in report and "失败" not in report
            if ok:
                success_count += 1
                print(f"✅ Success ({duration:.2f}s)")
            else:
                print(f"❌ Failed ({duration:.2f}s)")
        except Exception as exc:
            duration = time.time() - start
            print(f"❌ Exception ({duration:.2f}s): {exc}")

    print("\n" + "=" * 60)
    print(f"📊 Summary: {success_count}/{len(candidates)} passed")
    print("=" * 60)


if __name__ == "__main__":
    main()
