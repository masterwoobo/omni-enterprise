class PermissionDenied(Exception):
    """Raised by permissions.check() when an action is not allowed.

    Caught at the API layer and converted to HTTP 403.
    """
    def __init__(self, action: str, reason: str = "not allowed"):
        self.action = action
        self.reason = reason
        super().__init__(f"{action}: {reason}")
