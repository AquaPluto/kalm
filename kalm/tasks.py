import time
from datetime import datetime
import celery
from celery import shared_task
from utils.models import StatusBaseModel
from .models import BuildTask, DeploymentUnit
from .kube import load_from_text, to_job, DEFAULT_CLIENT, K8sClient, to_deployment
from importlib import import_module


class HistoryTask(celery.Task):
    def before_start(self, task_id, args, kwargs):
        pk, user_id, task_model_class_name, filter_kwargs = args
        m, _, c = task_model_class_name.rpartition(".")
        mod = import_module(m)
        mod_cls = getattr(mod, c)
        self.request.mod_cls = mod_cls  # 加入到当前任务的上下文中传递

        # BuildTask.objects.filter(pk=pk).update(
        mod_cls.objects.filter(**filter_kwargs).update(
            # status=BuildTask.STARTED,
            status=StatusBaseModel.STARTED,
            executor_id=user_id, task_id=task_id,  # 这里增加task_id
            started_at=datetime.now(), updated_at=datetime.now()
        )  # 用pk更新一条

    def after_return(self, status, retval, task_id, args, kwargs, einfo):
        pk, user_id, task_model_class_name, filter_kwargs = args
        status_value = getattr(BuildTask, status)
        mod_cls = self.request.mod_cls

        # BuildTask.objects.filter(pk=pk).update(
        mod_cls.objects.filter(**filter_kwargs).update(
            status=status_value, ended_at=datetime.now(),
            updated_at=datetime.now()
        )  # 用pk更新一条


@shared_task(base=HistoryTask, bind=True)
def build_image(self, pk, user_id, task_model_class_name="", filter_kwargs: dict = None):
    values = BuildTask.objects.filter(pk=pk).values("build_yaml").first()  # None or {'build_yaml':'xxxxx'}
    job = to_job(load_from_text(values['build_yaml']))
    job_name = job.metadata.name
    try:
        DEFAULT_CLIENT.batch.create_namespaced_job(DEFAULT_CLIENT.namespace, job)  # 创建Job
    except Exception as e:
        print(f"job提交失败：{e}")
        raise e
    print(f"job成功提交")
    # 开始轮询状态
    while True:
        job = DEFAULT_CLIENT.batch.read_namespaced_job_status(job_name, DEFAULT_CLIENT.namespace)  # V1Job
        print(f"{job_name}++++++++++++++++++++++++++++++++")
        status = job.status  # V1JobStatus {'failed': None, 'succeeded': 1}
        if status.failed:
            raise Exception(f"Job [{job_name}] failed")
        elif status.succeeded:
            return
        time.sleep(5)


@shared_task(bind=True, base=HistoryTask)
def deploy(self, pk, user_id, task_model_class_name="", filter_kwargs: dict = None):
    values = DeploymentUnit.objects.filter(pk=pk).values('deploy_yaml', 'cluster__kube_config', 'namespace').first()
    # print(values)
    print(values['namespace'])
    c = K8sClient(config_dict=load_from_text(values['cluster__kube_config']), namespace=values['namespace'])
    d = to_deployment(load_from_text(values['deploy_yaml']))
    try:
        c.apps_v1_api.create_namespaced_deployment(c.namespace, body=d)  # 创建Deployment
    except Exception as e:
        print(f"job提交失败：{e}")
        raise e
    print(f"job成功提交")
