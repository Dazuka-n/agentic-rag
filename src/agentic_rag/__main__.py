"""``python -m agentic_rag`` runs the API server."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "agentic_rag.api.app:create_app",
        factory=True,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        log_config=None,  # structlog owns logging
    )
