"""
llm.py — DeepSeek LLM client and tool-calling loop.

Uses the OpenAI-compatible API exposed by OpenRouter, so the openai SDK
works without modification. Switching to a different model requires only
changing OPENROUTER_MODEL in .env — no code changes needed.

Tool-calling loop:
  The LLM may respond with one or more tool calls instead of (or before) a
  text response. The loop processes all tool calls, appends their results to
  the message history, and re-submits to the LLM until it returns a plain
  text response with no tool calls. This allows multi-step reasoning:
  e.g. consultar_stock → calcular_precio → crear_orden in a single turn.
"""

import json
import os
from openai import AsyncOpenAI
from agent.prompts import SYSTEM_PROMPT
from agent.tools import TOOLS

# ── Client setup ──────────────────────────────────────────────────────────────
# Instantiated once at module level. AsyncOpenAI is safe to share across
# concurrent coroutines — it uses httpx internally with connection pooling.
_client = AsyncOpenAI(
    api_key=os.environ["OPENROUTER_API_KEY"],
    base_url="https://openrouter.ai/api/v1",   # OpenRouter's OpenAI-compatible endpoint
)

# Default model; can be overridden per environment via .env
_MODEL = os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-chat")


async def run_agent_loop(history: list[dict], tool_executor) -> str:
    """Run the LLM + tool-calling loop and return the final text response.

    Args:
        history:       The conversation history as a list of role/content dicts,
                       already including the latest user message.
        tool_executor: An async callable(name, args) -> dict that executes a
                       tool by name. Provided by the Telegram router so the
                       correct db pool and bot instance are captured in the closure.

    Returns:
        The final plain-text reply from the LLM, ready to send to the client.

    Loop logic:
        1. Prepend the system prompt to the history and call the LLM.
        2. If the response contains tool calls:
           a. Append the assistant's tool-call message to the running message list.
           b. Execute each tool call and append a 'tool' role message with the result.
           c. Re-submit the updated messages to the LLM.
        3. When the LLM returns a response with no tool calls, return the text.
    """
    # System prompt is always first; conversation history follows.
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history

    while True:
        response = await _client.chat.completions.create(
            model=_MODEL,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",   # LLM decides whether to call a tool or respond directly
        )

        msg = response.choices[0].message

        # No tool calls: the LLM produced a final text response. Exit the loop.
        if not msg.tool_calls:
            return msg.content or ""

        # Append the assistant's tool-call message so the LLM sees its own decisions
        # in the next iteration. Required by the OpenAI message format.
        messages.append(msg)

        # Execute every tool the LLM requested and append each result.
        for call in msg.tool_calls:
            result = await tool_executor(
                call.function.name,
                json.loads(call.function.arguments),
            )
            # Tool results must reference the tool_call_id so the LLM can match
            # each result to its corresponding call when multiple tools are requested.
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False, default=str),
            })
        # Loop: re-submit the updated messages including tool results
