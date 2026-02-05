import yaml
from yaml import safe_load, dump
from jsonpath_ng.ext import parse
from django.conf import settings
import json
import copy
import inspect
from datetime import datetime
from kubernetes import client, config
from kubernetes.client import Configuration, ApiClient
from kubernetes.client import V1Job, V1Namespace, V1ObjectMeta, V1ConfigMap
from kubernetes.client.exceptions import ApiException

# 遍历 kubernetes.client 模块的所有属性
# 构建一个字典：{"V1Job": <class V1Job>, "V1Pod": <class V1Pod>, ...}
# 后续可通过字符串 "V1Job" 快速找到对应的类，用于反序列化
ALL_K8S_TYPES = {class_name: cls for class_name, cls in
                 client.__dict__.items() if inspect.isclass(cls) and
                 cls.__module__.startswith("kubernetes.client.models.")}


# 通用反序列化
# 将字典转为 JSON 字符串 → 包装成 Response 对象（模拟 HTTP 响应体）→ 调用 ApiClient.deserialize() 将其转换为真正的 K8s 对象（如 V1Job 实例）。
# 为什么要包装成 Response？因为 deserialize 方法内部期望一个有 .data 属性的对象
def to_k8s_object(spec_dict: dict, k8s_type: str):
    if k8s_type not in ALL_K8S_TYPES:
        raise ValueError(f"{k8s_type}非法，不是Kubernetes的类型")
    return client.ApiClient().deserialize(Response(json.dumps(spec_dict)), k8s_type)


def to_job(job_dict: dict) -> V1Job:
    return to_k8s_object(job_dict, "V1Job")


def to_deployment(deployment_dict: dict):
    return to_k8s_object(deployment_dict, "V1Deployment")


class K8sClient:
    default_namespace = "buildah"
    default_config_file = r'/home/block/.kube/config'

    def __init__(self, config_file: str = None, config_dict: dict = None, namespace: str = None):
        """
        :param config_file: kubeconfig 文件路径
        :param config_dict: kubeconfig的内容反序列化后的字典，比config_file优先
        :param namespace: 使用的命名空间，为空则使用默认
        """
        # 两种方式初始化
        self.configuration = Configuration()
        if config_dict:
            config.load_kube_config_from_dict(
                config_dict, client_configuration=self.configuration
            )
        else:
            config.load_kube_config(
                config_file=config_file or self.default_config_file,
                client_configuration=self.configuration
            )
        self.api_client = ApiClient(configuration=self.configuration)  # 使用指定的配置来创建client
        self.api = client.CoreV1Api(self.api_client)  # 使用当前配置的client连接到的api对象,用于操作 Pod、Namespace、ConfigMap 等
        self.batch = client.BatchV1Api(self.api_client)  # 使用当前配置的client创建的批处理对象,用于操作 Job、CronJob
        self.apps_v1_api = client.AppsV1Api(self.api_client)  # 使用当前配置的client创建的Apps对象，用于操作deployment
        self.namespace = namespace or self.default_namespace

    def check_kubernetes(self, create=False):
        # === check Namespace ===
        try:
            namespace = self.api.read_namespace(self.namespace)
            print(type(namespace), namespace, "@@@")
            # kubectl create ns wu
            print("~" * 30)
        except ApiException as e:
            if e.status == 404 and create:  # Not Found 且 要创建
                body = V1Namespace(metadata=V1ObjectMeta(name=self.namespace))
                self.api.create_namespace(body)
            else:
                raise e
        # === check ConfigMap ===
        config_map_name = "buildah-registries"
        build_registries_conf_path = f"{settings.BASE_DIR}/kalm/config/registries.conf"
        try:
            buildah_regitries = self.api.read_namespaced_config_map(config_map_name, self.namespace)
            print(type(buildah_regitries), buildah_regitries)
            print("~" * 30)
        except ApiException as e:
            if e.status == 404 and create:
                try:
                    with open(build_registries_conf_path, encoding='utf-8') as f:
                        body = V1ConfigMap(
                            metadata=V1ObjectMeta(name=config_map_name),
                            data={'registries.conf': f.read()}
                        )

                        self.api.create_namespaced_config_map(self.namespace, body)
                except Exception:
                    raise
            else:
                raise e


# Kubernetes检查成功才能启动项目
DEFAULT_CLIENT = K8sClient()
DEFAULT_CLIENT.check_kubernetes(create=True)  # 默认不创建名词空间、ConfigMap


class Response:
    def __init__(self, data):
        self.data = data


def load_from_yaml(yaml_file):
    with open(yaml_file, 'r', encoding='utf-8') as f:
        job_template: dict = safe_load(f)
    return job_template  # 返回job的模板，每次提交任务参数修改模板值


def load_from_text(text: str) -> dict:
    return safe_load(text)


def dump_to_yaml(job: V1Job) -> str:
    return dump(client.ApiClient().sanitize_for_serialization(job))


JOB_TEMPLATE_DICT = load_from_yaml(f"{settings.BASE_DIR}/kalm/config/buildjob.yaml")

def update_job(template: dict, *, active_deadline_seconds=None, ttl_seconds_after_finished=None, git_repo_url='',
               commit_id=None, backoff_limit=None, image_name=None, image_tag=None, dockerfile="Dockerfile",
               requests_cpu="200m", requests_memory="256Mi", limits_cpu="400m", limits_memory="512Mi"):
    job_dict = copy.deepcopy(template)  # 深拷贝
    expr_map = {  # jsonpath -> value
        "metadata.name": f"build-job-{datetime.now():%y%m%d-%H%M%S-%f}",  # 每一个Job名字不同
        "spec.activeDeadlineSeconds": active_deadline_seconds,
        "spec.ttlSecondsAfterFinished": ttl_seconds_after_finished,
        "spec.backoffLimit": backoff_limit,
        "$..containers[?name='buildah-build'].env[?name = 'GIT_REPO_URL'].value": git_repo_url,
        "$..containers[?name='buildah-build'].env[?name='COMMIT_ID'].value": commit_id,
        "$..containers[?name='buildah-build'].env[?name = 'IMAGE_NAME'].value": image_name,
        "$..containers[?name='buildah-build'].env[?name='TAG'].value": image_tag,
        "$..containers[?name='buildah-build'].env[?name = 'DOCKERFILE'].value": dockerfile,
        "$..containers[?name='buildah-build'].resources.requests.cpu": f"{requests_cpu}m",
        "$..containers[?name='buildah-build'].resources.requests.memory": f"{requests_memory}Mi",
        "$..containers[?name='buildah-build'].resources.limits.cpu": f"{limits_cpu}m",
        "$..containers[?name='buildah-build'].resources.limits.memory": f"{limits_memory}Mi",
    }

    for k, v in expr_map.items():
        t = parse(k).find(job_dict)  # list
        # print(type(t), t)
        # if len(t) == 1 and v is not None: # 必须且只能找到一个配置项
        if len(t) == 1:  # 必须且只能找到一个配置项
            parse(k).update(job_dict, v)
    return job_dict
