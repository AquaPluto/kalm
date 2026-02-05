from rest_framework.routers import SimpleRouter
from .views import ProjectViewSet, BuildTaskViewSet, ClusterViewSet, DeploymentUnitViewSet

router = SimpleRouter()
router.register('projects', ProjectViewSet)
router.register('buildtasks', BuildTaskViewSet)
router.register('clusters', ClusterViewSet)
router.register('deploymentunits', DeploymentUnitViewSet)
urlpatterns = [] + router.urls
