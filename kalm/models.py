import yaml
from django.db import models
from celery.states import PRECEDENCE
from django.db.models.fields import IntegerField
from system.models import UserProfile
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.conf import settings
from utils.consts import DNS_PATTERN
from kalm.kube import K8sClient
from django.core.cache import cache

from utils.models import StatusBaseModel

EXCLUDED_NAMESPACE_PRFIXES = ['kube-', 'ingress-']


class Project(models.Model):
    class Meta:
        db_table = "kalm_projects"
        constraints = [
            models.UniqueConstraint(fields=["name", "deleted_at"], name="unique_name")
        ]

    name = models.CharField(max_length=64)
    description = models.CharField(max_length=255, null=True, blank=True)
    deleted_at = models.PositiveIntegerField(default=0)  # 记录UTC时间戳的正整数秒数


def update_choices(cls):
    default_value = 2
    for i, v in enumerate(PRECEDENCE):
        name = str(v).upper()
        setattr(cls, name, i)
        if name == 'NONE':
            default_value = i
    f = getattr(cls, 'status')
    field: IntegerField = f.field  # f是描述器，它的field属性是字段
    field.default = default_value  # 缺省值
    return cls


class BuildSetting(models.Model):
    class Meta:
        abstract = True  # 没有表

    # 这些配置项在执行任务前还会弹出来确认参数
    git_repo_url = models.CharField(max_length=255)  # 待克隆下来打包的Git仓库中的项目代码
    dockerfile_path = models.CharField(max_length=255, default='Dockerfile')
    # 可以更换Dockerfile的路径
    commit_id = models.CharField(max_length=128, null=True, blank=True)
    active_deadline_seconds = models.PositiveIntegerField(default=3600, validators=[MinValueValidator(60),
                                                                                    MaxValueValidator(
                                                                                        3600 * 24)])  # 1小时
    registry = models.CharField(max_length=255, default=settings.KALM_REGISTRY)
    image_name = models.CharField(max_length=128, null=True, blank=True)
    image_tag = models.CharField(max_length=64, default="latest", null=True, blank=True)
    # 打包容器的资源
    cpu_request = models.PositiveIntegerField(default=1000, verbose_name="m，毫核")
    memory_request = models.PositiveIntegerField(default=1000, verbose_name="Mi，兆字节")
    cpu_limit = models.PositiveIntegerField(default=2000, verbose_name="m，毫核(")
    memory_limit = models.PositiveIntegerField(default=2000, verbose_name="Mi，兆字节")
    # 当前项目打包配置后生成的job yaml
    build_yaml = models.TextField(null=True)


@update_choices
class BuildTask(BuildSetting):
    class Meta:
        db_table = "kalm_buildtasks"

    STATUS = list(enumerate(map(lambda x: str(x).upper(), PRECEDENCE)))
    project = models.ForeignKey(Project, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    creator = models.ForeignKey(UserProfile, on_delete=models.PROTECT, null=True, related_name="creators")
    status = models.IntegerField(choices=STATUS)
    updated_at = models.DateTimeField(auto_now=True)  # 状态更新数据更新时更新此时间
    # 执行时信息，执行时填充
    executor = models.ForeignKey(UserProfile, on_delete=models.PROTECT, null=True, related_name="executors")
    started_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)
    task_id = models.CharField(max_length=100, null=True)  # celery task_id


class Cluster(models.Model):
    """存储K8s集群信息"""

    class Meta:
        db_table = "kalm_clusters"

    name = models.CharField(max_length=64, validators=[RegexValidator(DNS_PATTERN)])
    kube_config = models.TextField()  # 集群的配置内容
    registry = models.CharField(max_length=255, null=True, blank=True)  # image仓库。如果有就替换BuildSetting中的registry
    description = models.CharField(max_length=255, null=True, blank=True)

    @property
    def namespace(self):
        """cached namespaces"""
        cache_key = f"cluster:{self.pk}:namespaces"
        namespaces = cache.get(cache_key)  # 会被pickle反序列化
        if namespaces is not None:  # 使用缓存
            return namespaces
        namespaces = self._get_namespaces_from_k8s()  # list
        cache.set(cache_key, namespaces, timeout=60)  # namespaces会被pickle序列化
        return namespaces

    def _get_namespaces_from_k8s(self) -> list:
        names = []
        try:
            c = K8sClient(config_dict=yaml.safe_load(self.kube_config))
            with c.api_client:
                print("enter with c.apiclient~~~~~~~~~~")
                namespace_names = [item.metadata.name for item in c.api.list_namespace().items]
                names = []
                for name in namespace_names:
                    for prefix in EXCLUDED_NAMESPACE_PRFIXES:
                        if name.startswith(prefix):
                            break
                    else:
                        names.append(name)
        except Exception as e:
            print(e)
        return names


class DeploymentUnit(models.Model):
    class Meta:
        db_table = "kalm_deployment_units"
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'cluster', 'namespace'],
                name="unique_project_cluster_ns")
        ]

    project = models.ForeignKey(Project, on_delete=models.PROTECT)  # 通过项目可以查看成功打包的image
    buildtask = models.ForeignKey(BuildTask, on_delete=models.PROTECT)  # 查看image_name\tag\registy\status
    cluster = models.ForeignKey(Cluster, on_delete=models.PROTECT)  # 选择部署的集群，通过不同的config
    namespace = models.CharField(max_length=60, validators=[RegexValidator(DNS_PATTERN)])
    deploy_yaml = models.TextField()  # 不能为空，前端新增的时候应该从后端返回一个模板的内容让浏览器的修改完提交


class TaskBaseModel(models.Model):
    class Meta:
        abstract = True  # 没有数据库的表

    updated_at = models.DateTimeField(auto_now=True)  # 状态更新数据更新时更新此时间
    # 执行时信息，执行时填充
    executor = models.ForeignKey(
        UserProfile, on_delete=models.PROTECT, null=True,
        related_name="%(app_label)s_%(class)s_executors",
    )
    started_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)
    task_id = models.CharField(max_length=100, null=True)  # celery task_id


class DeploymentTask(StatusBaseModel, TaskBaseModel):
    class Meta:
        db_table = "kalm_deployment_tasks"

    deployment_unit = models.OneToOneField(DeploymentUnit, on_delete=models.PROTECT)
