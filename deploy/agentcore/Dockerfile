# LZ-Agent runtime container for Amazon Bedrock AgentCore Runtime (bring your own container).
# AgentCore runs containers on ARM64; build with:  docker buildx build --platform linux/arm64 -t lz-agent:latest -f deploy/agentcore/Dockerfile .
FROM public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

# boto3 enables the Bedrock Converse provider, S3 session store and AWS discovery; everything else is stdlib.
RUN pip install --no-cache-dir "boto3>=1.35"

COPY src /app/src
COPY examples /app/examples

RUN useradd --create-home --uid 10001 lzagent && mkdir -p /tmp/lz-sessions && chown lzagent /tmp/lz-sessions
USER lzagent

EXPOSE 8080
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/ping', timeout=3)"
CMD ["python", "-m", "lz_agent.runtime_server", "--port", "8080", "--out", "/tmp/lz-sessions"]
