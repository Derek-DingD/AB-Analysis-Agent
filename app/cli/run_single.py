import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "app"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from app import ABAgent, AgentRuntime


def main():
    parser = argparse.ArgumentParser(description="Run A/B analysis for one Excel file.")
    parser.add_argument("file", nargs="?", default="test_irregular_data.xlsx", help="Excel file path")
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
    print(f"🚀 Running analysis: {args.file}")
    if args.engine == "graph":
        result = runtime.run_with_artifacts(args.file)
        report = result.get("report", "")
        ingestion_meta = result.get("ingestion_meta", {})
        print(
            f"engine_used={result.get('engine_used')} "
            f"trace_id={result.get('trace_id')} "
            f"fallback_used={result.get('fallback_used')} "
            f"runtime_ms={result.get('runtime_ms')} "
            f"parsing_mode={ingestion_meta.get('parsing_mode', 'legacy_raw')} "
            f"quality_flags={ingestion_meta.get('quality_flags', [])}"
        )
    else:
        result = agent.run_with_artifacts(args.file)
        report = result.get("report", "")
        ingestion_meta = result.get("ingestion_meta", {})
        print(
            f"engine_used=legacy "
            f"parsing_mode={ingestion_meta.get('parsing_mode', 'legacy_raw')} "
            f"quality_flags={ingestion_meta.get('quality_flags', [])}"
        )

    print("\n" + "=" * 60)
    print("📊 Final Report")
    print("=" * 60)
    print(report)
    print("=" * 60)


if __name__ == "__main__":
    main()
