class PipelineError(Exception):
    """An expected pipeline failure that is safe to return through the API."""


class ServiceUnavailableError(Exception):
    """The local worker cannot currently accept jobs."""
