__all__ = ["ABAgent", "AgentRuntime", "DataIngestionService"]


def __getattr__(name):
    if name == "ABAgent":
        from .agent.agent import ABAgent
        return ABAgent
    if name == "AgentRuntime":
        from .pipeline.runtime import AgentRuntime
        return AgentRuntime
    if name == "DataIngestionService":
        from .data.input.ingestion import DataIngestionService
        return DataIngestionService
    raise AttributeError(f"module 'app' has no attribute '{name}'")