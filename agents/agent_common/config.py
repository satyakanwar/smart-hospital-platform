from sh_common.config import REPO_ROOT, BaseServiceSettings


class AgentSettings(BaseServiceSettings):
    uses_database: bool = False  # agent hosts and MCP tools are stateless; the orchestrator overrides this
    service_name: str = "agent"
    messaging_backend: str = "none"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/agent_db"

    # LLM: "azure" (Azure OpenAI with managed identity), "ollama" (local OpenAI-compatible), "none" (rules only)
    llm_provider: str = "azure"
    aoai_endpoint: str | None = None
    aoai_api_version: str = "2025-04-01-preview"  # needed for gpt-5 models and reasoning_effort
    aoai_api_key: str | None = None  # local experiments only; Azure uses managed identity
    chat_deployment: str = "gpt-5-mini"
    chat_model: str = "gpt-5-mini"  # model behind the deployment; decides which request options are valid
    reasoning_effort: str = "minimal"
    embed_deployment: str = "text-embedding-3-small"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.1"
    llm_timeout_s: float = 20.0
    max_tokens_per_request: int = 800
    daily_token_budget: int = 200_000  # per agent

    # Tools, retrieval and approvals
    mcp_tools_url: str = "http://localhost:8090"
    rag_backend: str = "local"  # local | azure
    search_endpoint: str | None = None
    search_index: str = "citycare-kb"
    search_api_key: str | None = None  # optional; managed identity is used when empty
    knowledge_dir: str = str(REPO_ROOT / "data" / "knowledge")
    approval_timeout_min: int = 60
    checkpoint_ttl_hours: int = 24


settings = AgentSettings()
