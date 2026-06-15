"""
routers/admin_chat.py — POST /admin/chat endpoint for the admin operations assistant.

Receives the full conversation history from the admin Streamlit UI — including
the system message, which is owned by 04_admin/chat/prompts_admin.py and
prepended by the UI before sending. This endpoint is stateless and tool-aware:
it runs the LLM tool-calling loop and returns the assistant's text response.

Admin tools (agent/tools_admin.py) are applied server-side regardless of what
the UI sends, ensuring stock updates and order changes always go through the
services layer with proper ACID and audit-log guarantees.
"""

import json
import os

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.requests import Request
from openai import AsyncOpenAI
from pydantic import BaseModel

from agent.tools_admin import ADMIN_TOOLS, dispatch as admin_dispatch

router = APIRouter(tags=["admin-chat"])

_client = AsyncOpenAI(
    api_key=os.environ.get("OPENROUTER_API_KEY", ""),
    base_url="https://openrouter.ai/api/v1",
)
_MODEL = os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-chat")


async def _pool(request: Request):
    return request.app.state.db


async def _require_admin(x_admin_secret: str = Header(...)):
    if not x_admin_secret or x_admin_secret != os.environ.get("ADMIN_SECRET", ""):
        raise HTTPException(status_code=403, detail="Forbidden")


class ChatRequest(BaseModel):
    # Full conversation including the system message prepended by the admin UI.
    messages: list[dict]


async def _run_loop(messages: list[dict], pool) -> str:
    """LLM + tool-calling loop with admin tools.

    Mirrors the pattern in agent/llm.py but uses admin-specific tool schemas
    and dispatcher. Kept separate so client and admin tools can evolve independently.
    """
    while True:
        response = await _client.chat.completions.create(
            model=_MODEL,
            messages=messages,
            tools=ADMIN_TOOLS,
            tool_choice="auto",
        )
        msg = response.choices[0].message

        if not msg.tool_calls:
            return msg.content or ""

        messages.append(msg)

        for call in msg.tool_calls:
            result = await admin_dispatch(
                call.function.name,
                json.loads(call.function.arguments),
                pool=pool,
            )
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False, default=str),
            })


@router.post("/admin/chat")
async def admin_chat(
    body: ChatRequest,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """Run the admin LLM agent and return its response.

    The body.messages list must include the system message as the first item
    (sent by the admin UI which owns the system prompt). The endpoint applies
    admin tools server-side — the UI has no control over which tools are available.
    """
    reply = await _run_loop(list(body.messages), pool)
    return {"reply": reply}
