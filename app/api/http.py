"""Small HTTP constants shared by the endpoints."""

# Starlette renamed status.HTTP_422_UNPROCESSABLE_ENTITY to ..._CONTENT (RFC 9110) and the old
# name now warns. pyproject allows fastapi>=0.115, where only the old name exists, so the plain
# number works on every allowed version.
UNPROCESSABLE = 422