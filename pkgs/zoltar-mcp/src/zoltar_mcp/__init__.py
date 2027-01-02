class ToolError(Exception):
    """An error whose code and message are safe to return to the caller."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
