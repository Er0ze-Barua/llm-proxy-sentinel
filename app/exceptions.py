from fastapi import Request
from fastapi.responses import JSONResponse

class ExternalAPIException(Exception):
    def __init__(self , status_code: int, message: str):
        self.status_code = status_code
        self.message = message

async def external_api_exception_handler(request: Request, exc: ExternalAPIException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": "External API error",
            "detail": exc.message
        }
    )