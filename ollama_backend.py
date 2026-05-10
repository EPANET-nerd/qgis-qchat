import json
import re
import urllib.request
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str
    tool_calls: list = field(default_factory=list)


class OllamaBackend:
    def __init__(self, base_url: str = "http://localhost:11434", model: str = "gemma4:4b"):
        self.base_url = base_url.rstrip("/")
        self.model = model

    def _post(self, endpoint: str, payload: dict) -> dict:
        url = f"{self.base_url}{endpoint}"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read())

    def chat(self, messages: list, tools: list) -> LLMResponse:
        payload = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": False,
        }
        data = self._post("/api/chat", payload)
        message = data.get("message", {})
        return self._parse_response(message)

    def _parse_response(self, message: dict) -> LLMResponse:
        content = message.get("content", "") or ""
        tool_calls = []

        # Path 1: native tool_calls field
        if message.get("tool_calls"):
            for tc in message["tool_calls"]:
                fn = tc.get("function", {})
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                tool_calls.append(ToolCall(name=fn["name"], arguments=args))
            return LLMResponse(content=content, tool_calls=tool_calls)

        # Path 2: text-fenced JSON (fallback for models that emit tool calls in text)
        patterns = [
            r"```tool_code\s*(\{.*?\})\s*```",
            r"<tool_call>(.*?)</tool_call>",
            r"```json\s*(\{[^`]*\"name\"[^`]*\})\s*```",
        ]
        for pattern in patterns:
            for match in re.finditer(pattern, content, re.DOTALL):
                try:
                    obj = json.loads(match.group(1))
                    name = obj.get("name") or obj.get("tool")
                    args = obj.get("arguments") or obj.get("parameters") or {}
                    if name:
                        tool_calls.append(ToolCall(name=name, arguments=args))
                except json.JSONDecodeError:
                    pass
            if tool_calls:
                # Strip matched blocks from content
                content = re.sub(pattern, "", content, flags=re.DOTALL).strip()
                break

        return LLMResponse(content=content, tool_calls=tool_calls)

    def validate_connection(self) -> tuple:
        try:
            url = f"{self.base_url}/api/tags"
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read())
            models = [m.get("name", "") for m in data.get("models", [])]
            model_found = any(self.model in m for m in models)
            if not model_found:
                available = ", ".join(models) if models else "none"
                return False, f"Model '{self.model}' not found. Available: {available}"
            return True, f"Connected. Model '{self.model}' is available."
        except Exception as e:
            return False, f"Connection failed: {e}"
