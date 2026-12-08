# The Mosaix MCP server (stdio), for MCP directories and sandboxed runs.
# The site image is the other Dockerfile; this one is independent of it.
#
#   docker build -f mcp.Dockerfile -t mosaix-mcp .
#   docker run -i --rm mosaix-mcp                          # serves the example bakery vault, read-only
#   docker run -i --rm -v /path/to/vault:/vault mosaix-mcp /vault --index
FROM python:3.12-slim
ARG MOSAIX_VERSION=2.1.2
RUN pip install --no-cache-dir "mosaix-format==${MOSAIX_VERSION}" \
 && useradd --create-home mosaix
COPY --chown=mosaix example-vault-bakery/vault /home/mosaix/example-vault
USER mosaix
WORKDIR /home/mosaix
ENTRYPOINT ["mosaix-mcp"]
CMD ["/home/mosaix/example-vault", "--index"]
