import time

from app.agent.client import AIClient


class AuthService:
    def __init__(self):
        self._last_probe = None

    def get_api_status(self):
        return self._last_probe or self._configuration_status(AIClient())

    @staticmethod
    def _configuration_status(client):
        missing = client.configuration_errors()
        return {
            "ok": False,
            "state": "unconfigured" if missing else "ready_to_validate",
            "message": "请配置后端模型环境变量。" if missing else "模型已配置，请验证连接。",
            "checked_at": int(time.time()),
            "provider_hint": client.provider,
            "missing_requirements": missing,
            "next_action": "configure_model" if missing else "validate_api",
            "details": {"model": client.model} if client.model else {},
        }

    def validate_api(self):
        client = AIClient()
        status = self._configuration_status(client)
        if not status["missing_requirements"]:
            result = client.call_chat(
                messages=[{"role": "user", "content": "Reply with the single word OK."}],
                max_tokens=512,
            )
            if result.get("error"):
                status.update(state="error", message=result["error"])
            else:
                status.update(ok=True, state="ok", message="模型连接验证成功。", next_action="none")
        self._last_probe = status
        return status
