from celery.states import PRECEDENCE
from django.db import models
from django.db.models.fields import IntegerField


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


@update_choices
class StatusBaseModel(models.Model):
    class Meta:
        abstract = True  # 没有数据库的表

    # 状态可以和Celery的任务状态一致
    SUCCESS = 0  # (0, 'SUCCESS'), 在任务结束时，成功，返回执行结果
    FAILURE = 0  # (1, 'FAILURE') 任务执行结束，有异常，失败
    NONE = 0  # 任务还没有进入到celery的任务队列
    REVOKED = 0  # (3, 'REVOKED'), 任务执行超过了时限STARTED = 0 # (4, 'STARTED') 任务已经开始执行
    RECEIVED = 0  # (5, 'RECEIVED') worker从队列中拿走了了任务
    REJECTED = 0  # (6, 'REJECTED'),RETRY = 0 # (7, 'RETRY')
    PENDING = 0  # (8, 'PENDING') 任务在队列中等待被执行
    # 结果能获取的状态有 SUCCESS FAILURE REVOKED
    STATUS = list(enumerate(map(lambda x: str(x).upper(), PRECEDENCE)))
    # status = models.IntegerField(choices=STATUS, default=PENDING) # 使用makemigrations时PENGDING是0
    status = models.IntegerField(choices=STATUS)  # 使用装饰器修改缺省值
