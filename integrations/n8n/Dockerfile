# n8n with the sortdesk LINE workflows. Used by docker-compose.yml (profile line) and by the
# sortdesk-line service in render.yaml. See the LINE section of the README.
FROM n8nio/n8n:2.50.14

COPY --chown=node:node integrations/n8n/workflows /opt/sortdesk/workflows
COPY --chown=node:node integrations/n8n/changed-workflows.mjs integrations/n8n/start.sh /opt/sortdesk/

ENV GENERIC_TIMEZONE=Asia/Bangkok \
    TZ=Asia/Bangkok \
    # the workflows read LINE and sortdesk settings from the environment
    N8N_BLOCK_ENV_ACCESS_IN_NODE=false \
    N8N_PROXY_HOPS=1 \
    N8N_DIAGNOSTICS_ENABLED=false \
    N8N_VERSION_NOTIFICATIONS_ENABLED=false \
    N8N_PERSONALIZATION_ENABLED=false \
    N8N_TEMPLATES_ENABLED=false \
    # keep failed runs for a week, nothing of the ones that worked
    EXECUTIONS_DATA_SAVE_ON_SUCCESS=none \
    EXECUTIONS_DATA_PRUNE=true \
    EXECUTIONS_DATA_MAX_AGE=168

ENTRYPOINT ["tini", "--", "/opt/sortdesk/start.sh"]
