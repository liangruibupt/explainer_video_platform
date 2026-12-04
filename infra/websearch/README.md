# AgentCore Web Search gateway

The research step (`server/app/canvas/research.py`) searches the web through Amazon Bedrock
AgentCore Web Search (connector `web-search`), exposed as an MCP tool by an AgentCore Gateway
with IAM inbound auth. Region us-east-1. Cost: about $7 per 1000 queries.

| resource | name |
|---|---|
| IAM role (gateway outbound) | `evp-websearch-gateway-role`: trust `bedrock-agentcore.amazonaws.com`; `bedrock-agentcore:InvokeGateway` on `gateway/evp-websearch-gw-*`, `bedrock-agentcore:InvokeWebSearch` on `arn:aws:bedrock-agentcore:us-east-1:aws:tool/web-search.v1` |
| gateway | `evp-websearch-gw` (MCP, `AWS_IAM`, tag `project=explainer_video_platform`) |
| target | `web-search-tool` (connector `web-search`, configuration `WebSearch`, credential provider `GATEWAY_IAM_ROLE`) |
| MCP tool | `web-search-tool___WebSearch` (`query`, `maxResults` 1–25, `filters`) |

## Setup

```
~/.cache/explainer-video/venv/bin/python infra/websearch/setup_gateway.py [--also <other data dir>] [--check]
```

Idempotent: finds the gateway and target by name, creates what is missing, waits for READY,
prints the gateway URL and writes `{"gateway_url": ...}` to `data/websearch.json`
(`$EVP_DATA` if set). `--check` runs one test search. The script does not create IAM; the
role above must exist.

Permissions of the caller (the studio's credentials):
- setup: `bedrock-agentcore:CreateGateway/GetGateway/ListGateways/CreateGatewayTarget/GetGatewayTarget/ListGatewayTargets`,
  and `iam:PassRole` on `evp-websearch-gateway-role` (condition `iam:PassedToService = bedrock-agentcore.amazonaws.com`).
  A PassRole grant added to an EC2 instance role takes effect only after the instance
  credential rotates (up to about an hour).
- search: `bedrock-agentcore:InvokeGateway` on the gateway (inbound IAM auth).

## Config lookup (server)

`EVP_WEBSEARCH_URL` env → settings key `websearch_url` (when the settings store defines one)
→ `data/websearch.json`. With no URL, research runs from the model's own knowledge and
records `searched: false, error: "联网检索未配置"` in `research/facts.json`.

## Teardown

`aws bedrock-agentcore-control delete-gateway-target --gateway-identifier <id> --target-id <id>`,
then `delete-gateway --gateway-identifier <id>`, then delete the IAM role.
