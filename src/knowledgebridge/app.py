"""ASGI entry point for the KnowledgeBridge HTTP service."""

from .server import create_http_app

app = create_http_app()
