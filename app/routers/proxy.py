from fastapi import APIRouter, Depends, BackgroundTasks
from fastapi.responses import StreamingResponse
import httpx
from pydantic import BaseModel, Field
from app.dependencies import get_http_client, verify_token
from app.exceptions import ExternalAPIException

router = APIRouter(
    prefix="/v1/proxy",
    tags=["Proxy Layer"],
    dependencies=[Depends(verify_token)]
)

class PromptRequest(BaseModel):
    model: str = Field(default="meta-llama/Llama-3-8b-chat-hf")
    prompt: str
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)

async def track_metrics(prompt: str, model: str):
    print(f"[METRICS LOG]: Processed prompt targeting model: {model}")

@router.post("/stream")
async def proxy_stream_llm(
    payload: PromptRequest,
    background_tasks: BackgroundTasks,
    client: httpx.AsyncClient = Depends(get_http_client)
):
    background_tasks.add_task(track_metrics, payload.prompt, payload.model)

    try:
        response_stream = await client.send(
            client.build_request(
                "POST",
                "/chat/completions",
                json={
                    "model": payload.model,
                    "messages": [{"role": "user", "content": payload.prompt}],
                    "temperature": payload.temperature,
                    "stream": True
                }
            ),
            stream=True
        )
        
        if response_stream.status_code != 200:
            await response_stream.aclose()
            raise ExternalAPIException(
                status_code=response_stream.status_code,
                message="Upstream API service failure"
            )
            
    except httpx.HTTPError as e:
        raise ExternalAPIException(
            status_code=502,
            message=f"Network transport failure: {str(e)}"
        )

    async def token_generator():
        try:
            async for line in response_stream.aiter_lines():
                if line:
                    yield f"{line}\n\n"
        finally:
            await response_stream.aclose()

    return StreamingResponse(token_generator(), media_type="text/event-stream")