# LLM Proxy Sentinel

A FastAPI-based API gateway for securely routing requests to external LLM providers. The service handles authentication, request validation, response streaming, and background logging while keeping provider API keys hidden from clients.

Designed as a backend infrastructure project, it demonstrates asynchronous API development, streaming responses, connection pooling, dependency injection, and production-oriented service design.

## Key Features

* Secure bearer token authentication
* Asynchronous request handling with FastAPI
* Real-time token streaming from external LLM providers
* Persistent HTTP connection pooling using HTTPX
* Centralized error handling for upstream API failures
* Background logging and analytics
* Environment-based configuration management
* Modular and maintainable architecture

## Architecture Highlights

### Persistent Connection Pooling

The application creates a single shared `httpx.AsyncClient` during startup using FastAPI's lifespan events.

Instead of opening a new network connection for every request, connections are reused through an internal pool, reducing overhead and improving scalability under concurrent traffic.

### Real-Time Token Streaming

Responses from the upstream LLM provider are streamed back to clients using asynchronous generators.

This enables token-by-token delivery, making the service suitable for chat interfaces and other applications that benefit from real-time response streaming.

### Pre-Stream Error Validation

External API responses are validated before the streaming body begins.

By checking HTTP status codes upfront, provider-side failures such as authentication errors, invalid endpoints, or rate limits can be handled through a centralized exception layer instead of creating broken or partially-open streams.

### Background Analytics & Logging

Request metrics and analytics are processed using FastAPI's `BackgroundTasks`.

This allows logging operations to run after the response has already been sent, keeping client-facing latency unaffected by non-critical processing.

### Dependency-Based Security

Authentication and request validation are implemented through FastAPI dependencies.

This keeps security concerns isolated from transport and business logic, making the codebase easier to maintain, test, and extend.

## Technical Stack

| Component       | Technology        |
| --------------- | ----------------- |
| Framework       | FastAPI           |
| ASGI Server     | Uvicorn           |
| HTTP Client     | HTTPX (Async)     |
| Configuration   | Pydantic Settings |
| Package Manager | uv                |

## Project Structure

```text
llm-proxy-sentinel/
│
├── app/
│   ├── main.py
│   ├── routes/
│   ├── services/
│   ├── dependencies/
│   ├── middleware/
│   └── config/
│
├── .env
├── pyproject.toml
└── README.md
```

## Installation

### 1. Clone the Repository

```bash
git clone https://github.com/Er0ze-Barua/llm-proxy-sentinel.git
cd llm-proxy-sentinel
```

### 2. Create a Virtual Environment

```bash
uv venv
```

Activate it:

**Linux / macOS**

```bash
source .venv/bin/activate
```

**Windows**

```bash
.venv\Scripts\activate
```

### 3. Install Dependencies

```bash
uv pip install fastapi "uvicorn[standard]" httpx pydantic-settings
```

### 4. Configure Environment Variables

Create a `.env` file in the project root:

```env
API_BEARER_TOKEN=your-secure-gateway-token

LLM_API_BASE_URL=https://api.together.xyz/v1
LLM_API_KEY=your-external-provider-key
```

## Running the Application

Start the development server:

```bash
uvicorn app.main:app --reload
```

The API will be available at:

```text
http://127.0.0.1:8000
```

Interactive API documentation:

```text
http://127.0.0.1:8000/docs
```

## Request Flow

```text
Client Request
       │
       ▼
Bearer Token Validation
       │
       ▼
FastAPI Gateway
       │
       ▼
External LLM Provider
       │
       ▼
Stream Response Back To Client
       │
       ▼
Background Metrics & Logging
```

## Why This Project?

Frontend applications should never expose provider API keys directly to users.

This gateway acts as a secure middle layer between clients and external LLM providers by:

* Protecting provider credentials
* Enforcing authentication and validation rules
* Supporting streaming responses
* Centralizing logging and monitoring
* Providing a foundation for rate limiting, caching, and multi-provider routing

## Future Improvements

* Rate limiting
* Request caching
* Multi-provider support
* Usage analytics dashboard
* Observability with OpenTelemetry
* Containerized deployment with Docker

## License

This project is licensed under the MIT License.
