from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler


class Conflict(APIException):
    """409: the request is valid but clashes with current warehouse state."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current warehouse state."
    default_code = "conflict"


def api_exception_handler(exc, context):
    """Uniform error body: {"detail": str, "errors": {field: [messages]}}."""
    response = exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, ValidationError):
        data = response.data
        if isinstance(data, dict):
            errors = data
        else:
            errors = {"non_field_errors": data}
        response.data = {"detail": "Validation failed.", "errors": errors}
    else:
        detail = response.data.get("detail", "Request failed.") if isinstance(response.data, dict) else str(response.data)
        response.data = {"detail": str(detail), "errors": {}}
    return response
