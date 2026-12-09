from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    stop_reason: str = ""


def _http_post(url: str, headers: dict[str, str], body: dict[str, Any], timeout: int = 180) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body[:800]}") from exc


class ModelProvider:
    def __init__(
        self,
        provider: str,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        temperature: float = 0.0,
    ) -> None:
        self.provider = provider.lower()
        self.model = model
        self.temperature = temperature
        self.base_url = base_url
        self.api_key = api_key or self._resolve_key()

    def _resolve_key(self) -> str:
        env_map = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "xai": "XAI_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "local": "OPENAI_API_KEY",
        }
        var = env_map.get(self.provider, "OPENAI_API_KEY")
        val = os.environ.get(var, "")
        if not val and self.provider != "local":
            raise RuntimeError(f"Missing API key environment variable: {var}")
        return val or "local-no-key"

    def chat(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ModelResponse:
        if self.provider == "anthropic":
            return self._chat_anthropic(system_prompt, messages, tools)
        if self.provider == "gemini":
            return self._chat_gemini(system_prompt, messages, tools)
        return self._chat_openai_compat(system_prompt, messages, tools)

    def _chat_openai_compat(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ModelResponse:
        default_urls = {
            "openai": "https://api.openai.com/v1/chat/completions",
            "openrouter": "https://openrouter.ai/api/v1/chat/completions",
            "xai": "https://api.x.ai/v1/chat/completions",
            "deepseek": "https://api.deepseek.com/v1/chat/completions",
            "local": "http://localhost:8000/v1/chat/completions",
        }
        url = (self.base_url.rstrip("/") + "/chat/completions") if self.base_url else default_urls.get(self.provider, default_urls["openai"])
        oa_msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for m in messages:
            if m["role"] == "assistant":
                msg: dict[str, Any] = {"role": "assistant", "content": m.get("text") or ""}
                if m.get("tool_calls"):
                    msg["tool_calls"] = [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": json.dumps(tc["arguments"])},
                        }
                        for tc in m["tool_calls"]
                    ]
                oa_msgs.append(msg)
            elif m["role"] == "tool":
                oa_msgs.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            else:
                oa_msgs.append({"role": m["role"], "content": m["content"]})

        oa_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["parameters"],
                },
            }
            for t in tools
        ]
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": oa_msgs,
            "tools": oa_tools,
            "temperature": self.temperature,
        }
        raw = _http_post(url, headers, payload)
        choice = raw["choices"][0]
        msg_out = choice["message"]
        tcs: list[ToolCall] = []
        for idx, tc in enumerate(msg_out.get("tool_calls") or []):
            fn = tc.get("function", {})
            raw_args = fn.get("arguments", "{}")
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            tcs.append(ToolCall(id=tc.get("id", f"call_{idx}"), name=fn["name"], arguments=parsed_args))
        usage = raw.get("usage", {})
        return ModelResponse(
            text=msg_out.get("content") or "",
            tool_calls=tcs,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            stop_reason=str(choice.get("finish_reason", "")),
        )

    def _chat_anthropic(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ModelResponse:
        url = (self.base_url.rstrip("/") + "/v1/messages") if self.base_url else "https://api.anthropic.com/v1/messages"
        ant_msgs: list[dict[str, Any]] = []
        for m in messages:
            if m["role"] == "assistant":
                blocks: list[dict[str, Any]] = []
                if m.get("text"):
                    blocks.append({"type": "text", "text": m["text"]})
                for tc in m.get("tool_calls") or []:
                    blocks.append({"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": tc["arguments"]})
                ant_msgs.append({"role": "assistant", "content": blocks or [{"type": "text", "text": ""}]})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if ant_msgs and ant_msgs[-1]["role"] == "user" and isinstance(ant_msgs[-1]["content"], list):
                    ant_msgs[-1]["content"].append(block)
                else:
                    ant_msgs.append({"role": "user", "content": [block]})
            else:
                ant_msgs.append({"role": "user", "content": m["content"]})

        ant_tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
            for t in tools
        ]
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": self.model,
            "max_tokens": 8192,
            "system": system_prompt,
            "messages": ant_msgs,
            "tools": ant_tools,
            "temperature": self.temperature,
        }
        raw = _http_post(url, headers, payload)
        text_parts: list[str] = []
        tcs: list[ToolCall] = []
        for block in raw.get("content", []):
            if block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                tcs.append(ToolCall(id=block["id"], name=block["name"], arguments=block.get("input", {})))
        usage = raw.get("usage", {})
        return ModelResponse(
            text="\n".join(text_parts),
            tool_calls=tcs,
            prompt_tokens=int(usage.get("input_tokens", 0)),
            completion_tokens=int(usage.get("output_tokens", 0)),
            stop_reason=str(raw.get("stop_reason", "")),
        )

    def _chat_gemini(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ModelResponse:
        base = self.base_url.rstrip("/") if self.base_url else "https://generativelanguage.googleapis.com/v1beta"
        url = f"{base}/models/{self.model}:generateContent?key={self.api_key}"
        contents: list[dict[str, Any]] = []
        for m in messages:
            if m["role"] == "assistant":
                parts: list[dict[str, Any]] = []
                if m.get("text"):
                    parts.append({"text": m["text"]})
                for tc in m.get("tool_calls") or []:
                    parts.append({"functionCall": {"name": tc["name"], "args": tc["arguments"]}})
                contents.append({"role": "model", "parts": parts})
            elif m["role"] == "tool":
                part = {"functionResponse": {"name": m.get("name", "tool"), "response": {"output": m["content"]}}}
                if contents and contents[-1]["role"] == "user" and any("functionResponse" in p for p in contents[-1]["parts"]):
                    contents[-1]["parts"].append(part)
                else:
                    contents.append({"role": "user", "parts": [part]})
            else:
                contents.append({"role": "user", "parts": [{"text": m["content"]}]})

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "tools": [{"functionDeclarations": tools}],
            "generationConfig": {"temperature": self.temperature},
        }
        raw = _http_post(url, {"Content-Type": "application/json"}, payload)
        cand = raw["candidates"][0]
        parts_out = cand.get("content", {}).get("parts", [])
        text_parts: list[str] = []
        tcs: list[ToolCall] = []
        for idx, p in enumerate(parts_out):
            if "text" in p:
                text_parts.append(p["text"])
            elif "functionCall" in p:
                fc = p["functionCall"]
                tcs.append(ToolCall(id=f"gem_{idx}", name=fc["name"], arguments=fc.get("args", {})))
        usage = raw.get("usageMetadata", {})
        return ModelResponse(
            text="\n".join(text_parts),
            tool_calls=tcs,
            prompt_tokens=int(usage.get("promptTokenCount", 0)),
            completion_tokens=int(usage.get("candidatesTokenCount", 0)),
            stop_reason=str(cand.get("finishReason", "")),
        )
