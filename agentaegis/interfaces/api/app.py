"""FastAPI application for the AgentAegis service.

Only infrastructure endpoints belong here until the application use cases are
implemented. Business dependencies must be supplied through ``bootstrap``.
"""

from fastapi import FastAPI

from agentaegis import __version__


def create_app() -> FastAPI:
    """Create an API application without binding external business adapters."""
    application = FastAPI(title="AgentAegis API", version=__version__)

    @application.get("/api/health", tags=["system"])
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "agentaegis",
            "version": __version__,
        }

    return application


app = create_app()
