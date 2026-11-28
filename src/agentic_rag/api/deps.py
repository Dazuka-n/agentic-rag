"""FastAPI dependencies."""

from fastapi import Request

from agentic_rag.core import container as container_mod
from agentic_rag.core.container import Container


def get_container(request: Request) -> Container:
    """Return the process-wide container, building it if the lifespan has not run.

    The lazy branch exists for test clients that skip lifespan events; in production
    the lifespan in ``api.app`` always builds it first.
    """
    state = request.app.state
    if not hasattr(state, "container"):
        state.container = container_mod.build_container()
    container: Container = state.container
    return container
