"""
LLM 客户端：多 Provider 适配器

当前支持两路 LLM：
  - Triage: Gemini（通过本地 OpenAI 兼容代理）
  - Answer: DeepSeek（直连）

均使用 OpenAI SDK 兼容接口。
"""
from openai import OpenAI
from typing import Optional

from src.core.logger import get_logger

logger = get_logger(__name__)


class LLMClient:
    """统一 LLM 调用封装，底层使用 OpenAI-compatible SDK"""

    def __init__(self, api_key: str, base_url: Optional[str] = None, model: str = ""):
        self.model = model
        self.client = OpenAI(api_key=api_key, base_url=base_url)

    def chat(
        self,
        messages: list[dict],
        system_prompt: Optional[str] = None,
        response_format: Optional[dict] = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
    ) -> str:
        """通用 ChatCompletion 调用，附加可观测性 Token 拦截、费用折算以及线程安全流式打字机推送"""
        if system_prompt:
            messages = [{"role": "system", "content": system_prompt}, *messages]

        kwargs = dict(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if response_format:
            kwargs["response_format"] = response_format

        # ── 引入流式队列监听 ──
        from src.core.tracer import token_queue_var
        q = token_queue_var.get()

        # 只有在非 Triage/Action 节点（不需要 format_format={"type": "json_object"} 的情形下）且队列完好时，才进行 SSE 流式逐字投递
        is_streaming_flow = q is not None and not response_format

        if is_streaming_flow:
            kwargs["stream"] = True
            # 可选引入 stream_options 来获得原生的 usage 追踪
            try:
                kwargs["stream_options"] = {"include_usage": True}
            except Exception:
                pass

            resp_stream = self.client.chat.completions.create(**kwargs)
            chunks = []
            prompt_t, comp_t = 0, 0

            for chunk in resp_stream:
                # 提取流式 Token
                choices = getattr(chunk, "choices", [])
                if choices:
                    delta = choices[0].delta
                    text = getattr(delta, "content", "") or ""
                    if text:
                        chunks.append(text)
                        # 将单个 Token 安全塞入跨线程流式中转站
                        q.put(text)
                
                # 提取最终顺手吐出的 usage
                usage = getattr(chunk, "usage", None)
                if usage:
                    prompt_t = getattr(usage, "prompt_tokens", 0)
                    comp_t = getattr(usage, "completion_tokens", 0)

            content = "".join(chunks)
            if not comp_t:
                # L1 备用保底 Token 精准折算（若流返回包内没有附带 usage）
                prompt_t = len(str(messages)) // 3
                comp_t = len(content) // 2

        else:
            # ── 阻塞式（Triage/Action JSON 节点）──
            resp = self.client.chat.completions.create(**kwargs)
            content = resp.choices[0].message.content or ""
            usage = getattr(resp, "usage", None)
            prompt_t = getattr(usage, "prompt_tokens", 0) if usage else 0
            comp_t = getattr(usage, "completion_tokens", 0) if usage else 0

        # ── 可观测性落盘 ──
        from src.core.tracer import get_trace_id, SpanTracer
        trace_id = get_trace_id()
        if trace_id and prompt_t > 0:
            logger.debug(f"LLM API 捕获到使用量: Input={prompt_t}, Output={comp_t} [Model={self.model}]")
            with SpanTracer(span_name=f"llm_completion:{self.model}") as child_span:
                child_span.collect_tokens(self.model, prompt_t, comp_t)
                child_span.write_details("model", self.model)
                child_span.write_details("messages_count", len(messages))
                child_span.write_details("is_streamed", is_streaming_flow)
                child_span.write_details("prompt_sample", messages[-1]["content"] if messages else "")
                child_span.write_details("completion_reply", content[:120])

        return content


# ---------- 工厂方法 ----------

_triage_client: Optional[LLMClient] = None
_answer_client: Optional[LLMClient] = None


def get_triage_llm() -> LLMClient:
    """获取 Triage 用 LLM（Gemini 代理）"""
    global _triage_client
    if _triage_client is None:
        from src.config import settings

        _triage_client = LLMClient(
            api_key=settings.LLM_TRIAGE_KEY,
            base_url=settings.LLM_TRIAGE_BASE_URL or None,
            model=settings.LLM_TRIAGE_MODEL,
        )
    return _triage_client


def get_answer_llm() -> LLMClient:
    """获取 Answer 用 LLM（DeepSeek）"""
    global _answer_client
    if _answer_client is None:
        from src.config import settings

        _answer_client = LLMClient(
            api_key=settings.LLM_ANSWER_KEY,
            base_url=settings.LLM_ANSWER_BASE_URL or None,
            model=settings.LLM_ANSWER_MODEL,
        )
    return _answer_client
