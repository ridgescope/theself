from .auth import router as auth_router
from .labels import router as labels_router
from .oauth import router as oauth_router
from .projects import router as projects_router
from .search import router as search_router
from .sections import router as sections_router
from .spaces import router as spaces_router
from .statuses import router as statuses_router
from .tasks import router as tasks_router
from .task_comments import router as task_comments_router
from .task_placement import router as task_placement_router

__all__ = ["spaces_router", "projects_router", "sections_router", "labels_router", "statuses_router", "tasks_router", "task_comments_router", "task_placement_router", "search_router", "auth_router", "oauth_router"]
