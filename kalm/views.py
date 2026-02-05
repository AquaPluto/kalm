import datetime
import time
from django.conf import settings
from django.core.cache import cache
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from kubernetes.client import ApiException
from rest_framework.viewsets import ModelViewSet
from .models import Project, BuildTask, Cluster, DeploymentUnit, DeploymentTask
from .serializers import ProjectSerializer, ProjectSimpleSerializer, BuildTaskSerializer, BuildTaskListSerilaizer, \
    BuildTaskDetailSerilaizer, BuildTaskSelectSerilaizer, ClusterSerializer, ClusterListSerializer, \
    DeploymentUnitSeriralizer, DeploymentUnitListSerializer, DeploymentUnitDetailSeriralizer, ClusterSelectSerializer
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from utils.exceptions import ProjectNameExists
from .tasks import build_image
from .kube import K8sClient, load_from_text, to_deployment


class ProjectViewSet(ModelViewSet):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    search_fields = ['name']

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at=0)

    def get_serializer_class(self):
        if self.action == 'list' or self.action == 'select':
            return ProjectSimpleSerializer
        return super().get_serializer_class()

    @action(['get'], False)
    def check_name(self, request: Request):
        name = request.query_params.get('name', '').strip()
        # count = Project.objects.filter(name=name, deleted_at=0).count()
        count = self.get_queryset().filter(name=name).count()
        if count == 0:
            return Response({})
        else:
            raise ProjectNameExists

    def perform_destroy(self, instance):
        instance.deleted_at = int(time.time())  # utc当下的时间戳
        instance.save()

    @action(detail=False)
    def select(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        if page is not None:  # 有分页
            serializer = self.get_serializer(page, many=True)
            paginator = self.paginator  # PageNumberPagination
            validated_page_number = paginator.page.number  # 矫正过了，正整数，最大值是总页码
            if str(validated_page_number) == request.query_params.get('page', "1"):  # 都是字符串且相等说明页码合法
                return self.get_paginated_response(serializer.data)
        # 无分页或页码非法
        return self.get_paginated_response([])  # 页码不对、超界都无数据返回


class BuildTaskViewSet(ModelViewSet):
    queryset = BuildTask.objects.all()
    serializer_class = BuildTaskSerializer
    search_fields = ['project__name']  # ?search=web 模糊查询
    filterset_fields = ['project__name', 'project']  # ?project__name = xxx & project = 1 精确查询

    def get_serializer_class(self):
        if self.action == "list":  # 列表页区分新增和列表
            return BuildTaskListSerilaizer
        elif self.action == "retrieve":
            return BuildTaskDetailSerilaizer
        elif self.action == "select":
            return BuildTaskSelectSerilaizer
        return super().get_serializer_class()

    @action(detail=True, url_path="exec")  # /kalm/buildtasks/1/exec/
    def task_exec(self, request, pk=None):
        instance: BuildTask = self.get_object()
        if instance.status not in [BuildTask.NONE, BuildTask.FAILURE]:  # 状态不是NONE或FAILURE，说明开始执行了
            return Response({})
        # 异步提交任务
        instance.status = BuildTask.PENDING
        # instance.executor = request.user
        # instance.executor_id = request.user.id
        instance.updated_at = datetime.datetime.now()
        instance.save()
        # task = build_image.apply_async((instance, request.user.id)) # 不能使用instance因为不能Json序列化
        # task = build_image.apply_async((pk, request.user.id))  # 需要能序列化的参数
        task = build_image.apply_async((pk, request.user.id, "kalm.models.BuildTask", {"pk": pk}))  # 需要能序列化的参数
        return Response({"task_id": task.task_id})

    @action(detail=False)
    def select(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset()).filter(status=0)  # 成功状态
        page = self.paginate_queryset(queryset)

        if page is not None:  # 有分页
            serializer = self.get_serializer(page, many=True)
            paginator = self.paginator  # PageNumberPagination
            validated_page_number = paginator.page.number  # 矫正过了，正整数，最大值是总页码
            if str(validated_page_number) == request.query_params.get('page', "1"):  # 都是字符串且相等说明页码合法
                return self.get_paginated_response(serializer.data)
        # 无分页或页码非法
        return self.get_paginated_response([])  # 页码不对、超界都无数据返回


class ClusterViewSet(ModelViewSet):
    queryset = Cluster.objects.all()
    serializer_class = ClusterSerializer

    def get_serializer_class(self):
        if self.action == "select_options":
            return ClusterSelectSerializer
        if self.action == 'list':
            return ClusterListSerializer
        return super().get_serializer_class()

    @action(detail=False, url_path="select")
    def select_options(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    def _ping(self, kube_config: str):
        # 不处理任何异常
        d = load_from_text(kube_config)
        client = K8sClient(config_dict=d)
        ns_list = client.api.list_namespace(limit=1)
        print(ns_list)

    @action(['post'], False)
    def ping(self, request):
        kube_config = request.data.get('kube_config')
        print(type(kube_config), kube_config)
        try:
            self._ping(kube_config)
            return Response({'message': 'pong', 'code': 0})
        except Exception as e:
            print(e)
            return Response({'message': str(e), 'code': 127})

    @action(detail=True, methods=['get'], url_path='resources')
    def get_resources(self, request, pk=None):
        """
        GET /kalm/clusters/{id}/resources/?namespace=default
        返回指定 namespace 下的各类资源摘要
        """
        cluster = self.get_object()
        namespace = request.query_params.get('namespace', 'default')

        try:
            d = load_from_text(cluster.kube_config)
            client = K8sClient(config_dict=d, namespace=namespace)

            # 获取所有资源
            pods = client.api.list_namespaced_pod(namespace).items
            deployments = client.apps_v1_api.list_namespaced_deployment(namespace).items
            statefulsets = client.apps_v1_api.list_namespaced_stateful_set(namespace).items
            daemonsets = client.apps_v1_api.list_namespaced_daemon_set(namespace).items
            configmaps = client.api.list_namespaced_config_map(namespace).items
            secrets = client.api.list_namespaced_secret(namespace).items
            services = client.api.list_namespaced_service(namespace).items

            def pod_status(pod):
                phase = pod.status.phase
                if pod.metadata.deletion_timestamp:
                    return "Terminating"
                for condition in pod.status.conditions or []:
                    if condition.type == "Ready" and condition.status == "False":
                        return "NotReady"
                return phase

            def serialize_pod(pod):
                return {
                    "name": pod.metadata.name,
                    "status": pod_status(pod),
                    "ready": f"{sum(1 for c in pod.status.container_statuses or [] if c.ready)}/{len(pod.spec.containers)}",
                    "restarts": sum(c.restart_count for c in pod.status.container_statuses or []),
                    "age": pod.metadata.creation_timestamp.isoformat() if pod.metadata.creation_timestamp else None,
                }

            def simple_item(item):
                return {
                    "name": item.metadata.name,
                    "age": item.metadata.creation_timestamp.isoformat() if item.metadata.creation_timestamp else None,
                }

            def serialize_service(svc):
                # TYPE
                svc_type = svc.spec.type

                # CLUSTER-IP
                cluster_ip = svc.spec.cluster_ip or "None"

                # EXTERNAL-IP（可能有多个，取第一个或显示 <none>）
                external_ips = getattr(svc.spec, 'external_i_ps', []) or []
                external_ip = external_ips[0] if external_ips else "<none>"

                # PORT(S) 格式化为 "port:targetPort/protocol" 或 "port:nodePort/protocol"
                ports_str_list = []
                for port in svc.spec.ports:
                    if svc_type == "NodePort" and hasattr(port, 'node_port') and port.node_port:
                        # 显示为 80:30863/TCP
                        port_str = f"{port.port}:{port.node_port}/{port.protocol}"
                    else:
                        # ClusterIP 等：显示为 3306/TCP 或 80:8080/TCP（如果有 target_port）
                        target = getattr(port, 'target_port', None)
                        if target and str(target) != str(port.port):
                            port_str = f"{port.port}:{target}/{port.protocol}"
                        else:
                            port_str = f"{port.port}/{port.protocol}"
                    ports_str_list.append(port_str)

                ports_str = ", ".join(ports_str_list)

                return {
                    "name": svc.metadata.name,
                    "type": svc_type,
                    "cluster_ip": cluster_ip,
                    "external_ip": external_ip,
                    "ports": ports_str,
                    "age": svc.metadata.creation_timestamp.isoformat() if svc.metadata.creation_timestamp else None,
                }

            data = {
                "namespace": namespace,
                "pods": {
                    "count": len(pods),
                    "items": [serialize_pod(p) for p in pods]
                },
                "deployments": {
                    "count": len(deployments),
                    "items": [simple_item(d) for d in deployments]
                },
                "statefulsets": {
                    "count": len(statefulsets),
                    "items": [simple_item(s) for s in statefulsets]
                },
                "daemonsets": {
                    "count": len(daemonsets),
                    "items": [simple_item(d) for d in daemonsets]
                },
                "configmaps": {
                    "count": len(configmaps),
                    "items": [simple_item(c) for c in configmaps]
                },
                "secrets": {
                    "count": len(secrets),
                    "items": [simple_item(s) for s in secrets]
                },
                "services": {
                    "count": len(services),
                    "items": [serialize_service(svc) for svc in services]
                },
            }
            return Response(data)

        except ApiException as e:
            return Response({"error": f"Kubernetes API error: {e.reason} ({e.status})"}, status=500)
        except Exception as e:
            return Response({"error": str(e)}, status=500)

    @action(detail=True, methods=['get'], url_path='namespaces')
    def list_namespaces(self, request, pk=None):
        """获取该集群所有 namespace 列表"""
        cluster = self.get_object()
        try:
            d = load_from_text(cluster.kube_config)
            client = K8sClient(config_dict=d)
            namespaces = client.api.list_namespace().items
            return Response([ns.metadata.name for ns in namespaces])
        except Exception as e:
            return Response({"error": str(e)}, status=500)


class DeploymentUnitViewSet(ModelViewSet):
    queryset = DeploymentUnit.objects.all()
    serializer_class = DeploymentUnitSeriralizer

    def get_serializer_class(self):
        if self.action == "list":
            return DeploymentUnitListSerializer
        elif self.action == "retrieve":
            return DeploymentUnitDetailSeriralizer
        return super().get_serializer_class()

    @method_decorator(cache_page(60 * 60 * 24))  # 24 hours
    @action(detail=False, url_path="template")
    def deployment_tamplate(self, request):
        path = f"{settings.BASE_DIR}/kalm/config/deployment-template.yaml"
        with open(path, encoding='utf-8') as f:
            return Response({"template": f.read()})

    def perform_create(self, serializer):
        from django.db.transaction import atomic
        with atomic():
            # instance = super().perform_create(serializer) # 父类perform_create无返回值，完全覆盖它
            instance = serializer.save()
            DeploymentTask.objects.create(deployment_unit=instance)
            return instance

    @action(detail=True, url_path="exec")  # /kalm/deploymentunits/1/exec/
    def task_exec(self, request, pk=None):
        instance: DeploymentUnit = self.get_object()
        task, created = DeploymentTask.objects.get_or_create(
            deployment_unit=instance,
            defaults={
                'status': DeploymentTask.NONE,
                'executor_id': None,
                'task_id': '',
                # 其他必要字段设默认值
            }
        )
        if instance.deploymenttask.status != DeploymentTask.NONE:  # 状态不是NONE，说明开始执行了
            return Response({})

        task.status = DeploymentTask.PENDING
        task.executor_id = request.user.id
        task.updated_at = datetime.datetime.now()
        task.save()
        # 异步提交任务
        from .tasks import deploy
        task = deploy.apply_async((
            pk, request.user.id,
            "kalm.models.DeploymentTask",  # DeploymentTask类型不能序列化
            {"deployment_unit_id": pk}))  # 需要能序列化的参数

        return Response({"task_id": task.task_id})

    @action(detail=True, url_path="status")  # /kalm/deploymentunits/7/status/
    def task_status(self, request, pk=None):
        key = f"DeploymentTask:{pk}"
        if cache.has_key(key):
            status_dict = cache.get(key)
            print("走缓存")
        else:
            values = self.get_queryset().filter(pk=pk).values('id', 'namespace', 'cluster__kube_config',
                                                              'deploy_yaml').first()  # 基本不变可以缓存
            status_dict = {}
            if values:
                status_dict["namespace"] = values['namespace']
                deployment = to_deployment(load_from_text(values['deploy_yaml']))
                status_dict['name'] = deployment.metadata.name
                status_dict['kube_config'] = values['cluster__kube_config']
                cache.set(key, status_dict, 3600)
        status_dict['time'] = datetime.datetime.now()
        status_dict['status'] = None  # 状态是变化的，不能缓存
        try:
            client = K8sClient(config_dict=load_from_text(status_dict['kube_config']))
            deploy = client.apps_v1_api.read_namespaced_deployment(status_dict['name'], status_dict["namespace"])
            # 打印基本信息
            status_dict['Desired Replicas'] = deploy.spec.replicas
            status_dict['generation'] = deploy.metadata.generation
            status_dict['status'] = client.api_client.sanitize_for_serialization(deploy.status)
        except Exception as e:
            print(e)
        if 'kube_config' in status_dict:  # 去除配置
            status_dict.pop('kube_config')
        return Response(status_dict)
