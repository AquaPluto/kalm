import re

# https://regex101.com/r/eK9lPd/3
pattern = """\
^(?P<Name>(?<=^)(?:(?P<Domain>(?:(?:localhost|[\w-]+(?:\.[\w-]+)+)(?::\d+)?)|[\w]+:\d+)\/)?\/?\
(?P<Namespace>(?:(?:[a-z0-9]+(?:(?:[._]|__|[-]*)[a-z0-9]+)*)\/)*)\
(?P<Repo>[a-z0-9-]+))[:@]?\
(?P<Reference>(?<=:)(?P<Tag>[\w][\w.-]{0,127})\
|\
(?<=@)(?P<Digest>[A-Za-z][A-Za-z0-9]*(?:[-_+.][A-Za-z][A-Za-z0-9]*)*[:][0-9A-Fa-f]{32,}))?"""

image_regex = re.compile(pattern)


# 注意上面pattern中每一行行尾的反斜杠，是续行符。因为正则表达式太长了才切成了多行
# Name = Domain + Namespace + Repo
# Reference是对repo的某一个image的指向，可以是tag，也可以是Digest

def parse(image_name: str):
    """
   解析 Docker 镜像名称。
   支持格式: [registry/][namespace/]repo[:tag][@digest]
    """
    if match := image_regex.match(image_name.strip()):
        # print(match.groupdict())
        domain = match.group("Domain")
        name = match.group('Namespace') + match.group('Repo')
        # name = match.group("Name")[len(domain)+1] if domain else match.group("Name")
        return domain, name


test_lines = """\
alpine
alpine:latest
localhost/latest
library/alpine
localhost:1234/test
test:1234/blaboon
alpine:3.7
docker.example.edu/gmr/alpine:3.7
docker.example.com:5000/gmr/alpine@sha256:5a156ff125e5a12ac7ff43ee5120fa249cf62248337b6d04abc574c8
docker.example.co.uk/gmr/alpine/test2:latest
registry.dobby.org/dobby/dobby-servers/arthound:2019-08-08
owasp/zap:3.8.0
registry.dobby.co/dobby/dobby-servers/github-run:2021-10-04
docker.elastic.co/kibana/kibana:7.6.2
registry.dobby.org/dobby/dobby-servers/lerphound:latest
registry.dobby.org/dobby/dobby-servers/marbletown-poc:2021-03-29
marbles/marbles:v0.38.1
registry.dobby.org/dobby/dobby-
servers/loophole@sha256:5a156ff125e5a12ac7ff43ee5120fa249cf62248337b6d04abc574c8
sonatype/nexon:3.30.0
prom/node-exporter:v1.1.1
sosedoff/pgweb@sha256:5a156ff125e5a12ac7ff43ee5120fa249cf62248337b6d04abc574c8
sosedoff/pgweb:latest
registry.dobby.org/dobby/dobby-servers/arpeggio:2021-06-01
registry.dobby.org/dobby/antique-penguin:release-production
dalprodictus/halcon:6.7.5
antigua/antigua:v31
weblate/weblate:4.7.2-1
redis:4.0.01-alpine
registry.dobby.com/dobby/dobby-servers/github-run:latest
10.111.111.37:31468/webapp
"""

if __name__ == '__main__':
    for i, line in enumerate(test_lines.splitlines(), 1):
        # print(i, line)
        domain, name = parse(line.strip())
        print(i, line, f"domain={domain}", f"name={name}", sep="\n")
        print()
        # if i > 8: break
