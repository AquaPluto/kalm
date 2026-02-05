from django.conf import settings
from rest_framework import serializers
from .models import Project, BuildTask, Cluster, DeploymentUnit
from .kube import update_job, JOB_TEMPLATE_DICT, to_job, dump_to_yaml, to_deployment, load_from_text
from utils.docker_image_ref_parser import parse


class ProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = '__all__'


class ProjectSimpleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ['id', 'name']


class BuildTaskSerializer(serializers.ModelSerializer):
    """用于新增"""

    class Meta:
        model = BuildTask
        fields = '__all__'

    def validate(self, attrs):
        request = self.context.get('request')
        view = self.context.get('view')
        print(request.user.id)  # 从上下文中获取request.user
        # 如果creator字段没有，其字段级校验器不检查，所以用对象级校验器
        if "pk" not in view.kwargs:
            attrs['creator_id'] = request.user.id  # 新建，创建任务

        if result := parse(attrs['image_name']):  # 无法解析返回None，解析成功返回二元组
            domain, name = result
            if not domain:
                domain = settings.KALM_REGISTRY
            attrs['registry'] = domain
            attrs['image_name'] = name
        else:
            raise serializers.ValidationError(f"image_name格式错误 ={attrs['image_name']}")
        # attrs: BuildTask = BuildTask.objects.get(pk=1)
        job_dict = update_job(
            JOB_TEMPLATE_DICT,
            active_deadline_seconds=attrs["active_deadline_seconds"],
            ttl_seconds_after_finished=600,
            git_repo_url=attrs["git_repo_url"],
            commit_id=attrs.get("commit_id", "").strip() or None,
            backoff_limit=1,
            image_name=f"{domain}/{name}",
            image_tag=attrs["image_tag"],
            dockerfile=attrs["dockerfile_path"],
            requests_cpu=attrs["cpu_request"],
            requests_memory=attrs["memory_request"],
            limits_cpu=attrs["cpu_limit"],
            limits_memory=attrs["memory_limit"]
        )
        attrs["build_yaml"] = dump_to_yaml(to_job(job_dict))  # 保存当前规约
        return attrs


class BuildTaskListSerilaizer(serializers.ModelSerializer):
    """用于列表页"""
    project = ProjectSimpleSerializer()
    status = serializers.CharField(read_only=True, source='get_status_display')

    class Meta:
        model = BuildTask
        fields = ['id', 'project', 'status', 'registry', 'image_name', 'image_tag', 'commit_id']


class BuildTaskDetailSerilaizer(serializers.ModelSerializer):
    """用于详情页"""
    project = ProjectSimpleSerializer(read_only=True)
    status_label = serializers.CharField(read_only=True, source='get_status_display')
    creator = serializers.SlugRelatedField('username', read_only=True)
    executor = serializers.SlugRelatedField('username', read_only=True)

    class Meta:
        model = BuildTask
        fields = '__all__'


class BuildTaskSelectSerilaizer(serializers.ModelSerializer):
    """用于selector"""

    class Meta:
        model = BuildTask
        fields = ['id', 'registry', 'image_name', 'image_tag']


class ClusterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Cluster
        fields = '__all__'

    def validate_kube_config(self, value):
        try:
            request = self.context.get("request")
            view = self.context.get("view")
            view._ping(request.data.get('kube_config'))
            return value
        except Exception as e:
            raise serializers.ValidationError(str(e))


class ClusterListSerializer(serializers.ModelSerializer):
    """列表页"""

    class Meta:
        model = Cluster
        exclude = ['kube_config']


class ClusterSelectSerializer(serializers.ModelSerializer):
    namespace = serializers.SerializerMethodField()

    def get_namespace(self, obj):
        return obj.namespace  # 调用 @property

    class Meta:
        model = Cluster
        fields = ['id', 'name', 'namespace', 'registry']


class DeploymentUnitSeriralizer(serializers.ModelSerializer):
    class Meta:
        model = DeploymentUnit
        fields = '__all__'

    def validate_deploy_yaml(self, data):
        try:
            deployment = to_deployment(load_from_text(data))
            return dump_to_yaml(deployment)
        except Exception as e:
            print(e)
            raise serializers.ValidationError("deployment格式错误")


class DeploymentUnitListSerializer(serializers.ModelSerializer):
    project = ProjectSimpleSerializer(read_only=True)
    buildtask = BuildTaskSelectSerilaizer(read_only=True)
    cluster = serializers.SlugRelatedField('name', read_only=True)

    class Meta:
        model = DeploymentUnit
        exclude = ['deploy_yaml']


class DeploymentUnitDetailSeriralizer(serializers.ModelSerializer):
    project = ProjectSimpleSerializer(read_only=True)
    buildtask = BuildTaskSelectSerilaizer(read_only=True)
    cluster = serializers.SlugRelatedField('name', read_only=True)
    status = serializers.IntegerField(read_only=True, source="deploymenttask.status")  # 不是枚举值
    status_label = serializers.CharField(read_only=True, source="deploymenttask.get_status_display")
    updated_at = serializers.DateTimeField(read_only=True, source="deploymenttask.updated_at")
    started_at = serializers.DateTimeField(read_only=True, source="deploymenttask.started_at")
    ended_at = serializers.DateTimeField(read_only=True, source="deploymenttask.ended_at")
    executor = serializers.SlugRelatedField('username', read_only=True, source="deploymenttask.executor")
    task_id = serializers.CharField(read_only=True, source="deploymenttask.task_id")

    class Meta:
        model = DeploymentUnit
        fields = '__all__'
