"""Request parameters shared by routers."""
from fastapi import HTTPException, Request


def _query_names(dependant) -> set[str]:
    """Names of the query parameters a route takes, its dependencies included."""
    names = {param.alias for param in dependant.query_params}
    for dependency in dependant.dependencies:
        names |= _query_names(dependency)
    return names


def strict_query(request: Request) -> None:
    """Dependency: refuse query parameters the route does not declare.

    Without it a misspelled filter is ignored and the caller gets the whole
    list, believing it was filtered.
    """
    route = request.scope["route"]
    allowed = _query_names(route.dependant)
    unknown = sorted(set(request.query_params) - allowed)
    if unknown:
        raise HTTPException(status_code=422, detail=[
            {"type": "extra_forbidden", "loc": ["query", name], "msg": f"Unknown query parameter; this request takes: {', '.join(sorted(allowed))}"}
            for name in unknown
        ])
