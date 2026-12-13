"""HOA OS shared exception types."""


class ExternalSystemError(Exception):
    """Raised when an external system (e.g. the BeSeen REST API / door controller)
    returns an unexpected or invalid response."""

    def __init__(self, status_code, response_body=None, message=None):
        self.status_code = status_code
        self.response_body = response_body
        super().__init__(message or f"Request failed with status code: {status_code}")
