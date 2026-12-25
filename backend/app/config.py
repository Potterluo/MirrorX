"""Application configuration via pydantic-settings.

Reads from environment variables and optional .env file.
"""

from pydantic_settings import BaseSettings


def parse_cors_origins(origins: str) -> list[str]:
    """Parse CORS origins from comma-separated string or '*'."""
    if origins == "*":
        return ["*"]
    return [o.strip() for o in origins.split(",") if o.strip()]


class Settings(BaseSettings):
    """Centralized configuration with type validation and .env support."""

    # Application
    APP_VERSION: str = "1.0.0"
    # Default target registry prefix for the web UI's "new task" form and the
    # Agent API fallback. Set via DEFAULT_TARGET_REGISTRY env var.
    DEFAULT_TARGET_REGISTRY: str = "registry.example.com/your-project"
    # Optional Markdown file shown as the header "公告" dialog. Empty/unreadable
    # hides the entry. The path is resolved inside the container/host process.
    ANNOUNCEMENT_PATH: str = ""

    # Database
    DB_PATH: str = "data/sync.db"
    # Empty = built-in SQLite at DB_PATH. Set a PostgreSQL URL to use PG, e.g.
    # postgresql://mirrorx:secret@postgres:5432/mirrorx (psycopg 3 driver is
    # selected automatically). SQLite remains the zero-config default.
    DATABASE_URL: str = ""
    DATABASE_POOL_SIZE: int = 5
    DATABASE_MAX_OVERFLOW: int = 10
    DATABASE_POOL_TIMEOUT: int = 30
    DATABASE_POOL_RECYCLE: int = 1800
    DATABASE_CONNECT_TIMEOUT: int = 10
    # Local directory for model task config/log files and other runtime state
    # that is not stored in the database (independent of SQLite/PostgreSQL).
    STATE_DIR: str = "data"

    # Logging
    LOG_LEVEL: str = "INFO"

    # Sync engine
    SKOPEO_PATH: str = "skopeo"
    DEFAULT_RETRY_COUNT: int = 3
    # Total budget of a SINGLE sync attempt (read output + wait for process
    # exit). Previously this was applied per output line, which made slow
    # registry links effectively unbounded (a silent large-layer transfer
    # never hit it) while app-level retries monopolized concurrency slots.
    SYNC_TIMEOUT: int = 3600  # 1 hour default
    # Per-line inactivity timeout in seconds; 0 = disabled (default).
    # Disabled by default on purpose: a slow link legitimately stays silent
    # for a long time while transferring a large layer, so killing on
    # inactivity would abort valid transfers. Enable only when you know
    # skopeo output must flow continuously.
    SYNC_INACTIVITY_TIMEOUT: int = 0
    # Pre-flight check before the real copy: run `skopeo copy --dry-run` (1.13+)
    # to verify source/destination auth and push permission in seconds. Without
    # it, a slow link can spend 25+ minutes transferring a large blob only to
    # die with `unauthorized` at the push phase, then app-level retries repeat
    # the whole transfer.
    SYNC_PREFLIGHT: bool = True
    SYNC_PREFLIGHT_TIMEOUT: int = 120  # seconds; on timeout, continue without preflight

    # Skopeo enhanced options (1.17+)
    IMAGE_PARALLEL_COPIES: int = 3  # Parallel layer copies
    # Pass skopeo's global `--debug` flag (copy + list-tags): per-request HTTP
    # traces, retry decisions and layer details land in the container log and
    # in each SyncLog's output. Verbose — enable only while diagnosing.
    SKOPEO_DEBUG: bool = False
    # Per-registry egress control (multi-NIC hosts): when set, skopeo copy gets
    # `--src-proxy` / `--dest-proxy` so traffic to that side goes through the
    # given proxy (e.g. http://10.x.x.x:8080 with a specific egress NIC/ingress).
    # Empty = no flag (system env HTTP_PROXY still applies to both sides).
    SKOPEO_SRC_PROXY: str = ""
    SKOPEO_DEST_PROXY: str = ""

    # Global proxy: leave empty to use system proxy (HTTP_PROXY/HTTPS_PROXY from environment).
    # In K8s, set these as environment variables on the Deployment instead.

    # Webhook notification
    WEBHOOK_URL: str = ""
    WEBHOOK_TIMEOUT: int = 10

    # Registry authentication (mounted as files in K8s secrets)
    REGISTRY_AUTH_FILE: str = "/etc/skopeo/auth.json"

    # Image search (Docker Hub / Quay / GHCR / configured registries)
    IMAGE_SEARCH_ENABLED: bool = True
    # Include built-in public catalog providers: Docker Hub, Quay.io, GHCR and
    # aityp. Set false for intranet deployments that only use configured
    # internal mirror search endpoints and/or IMAGE_SEARCH_REGISTRIES.
    IMAGE_SEARCH_PUBLIC_SOURCES: bool = True
    # Verify TLS certificates for image-search outbound HTTP. Public catalogs
    # use HTTPS. In an intranet with a TLS-intercepting proxy / self-signed CA,
    # prefer trusting a corporate root CA (e.g. SSL_CERT_FILE); set false only
    # as a last resort. This flag does not alter skopeo sync TLS settings.
    IMAGE_SEARCH_TLS_VERIFY: bool = True
    # Per-request timeout in seconds for search APIs, tag listing and
    # mirror availability probes. Providers/probes run concurrently; tag
    # listing paginates until complete (up to the shared safety cap).
    IMAGE_SEARCH_TIMEOUT: float = 8.0
    # Empty = built-in mirror list (see features/images/config.py).
    # Set to "none" to disable mirror probing, or provide a JSON array of
    # {"id": "...", "name": "...", "upstream": "dockerhub|quay|ghcr",
    #  "registry": "mirror.example.com", "scheme": "https",
    #  "prefix": "docker",
    #  "auto_select": false,
    #  "search": true, "search_registry": "search.example.com",
    #  "search_name": "My Search"}. "scheme" may be "http" for internal
    #  registries and also controls the /v1/search proxy scheme. Optional
    #  "search" fields opt a Docker Hub mirror into Docker Search-compatible
    #  proxy search via /v1/search.
    IMAGE_SEARCH_MIRRORS: str = ""
    # JSON array of extra Registry v2 searchable catalogs, e.g.
    # [{"id": "harbor", "name": "Internal Harbor",
    #   "registry": "harbor.example.com", "scheme": "https"}]
    # Optional fields: "tls_verify" (default true), "description".
    IMAGE_SEARCH_REGISTRIES: str = ""

    # Model artifact domain (models are optional until MODEL_ROOT is configured)
    MODEL_ROOT: str = ""
    MODEL_HF_ENDPOINT: str = ""
    MODEL_HF_FALLBACK_ENDPOINTS: str = ""
    # Optional discovery-only endpoints. Empty = discover via the download
    # endpoint configuration above (backward compatible). Set these when the
    # download mirror only proxies repository content (no search/trend APIs).
    MODEL_HF_DISCOVERY_ENDPOINT: str = ""
    MODEL_MODELSCOPE_DISCOVERY_ENDPOINT: str = ""
    # huggingface_hub 1.x defaults to Xet storage, which many HF mirrors do not
    # support. Keep Xet disabled by default; set false only for upstreams that
    # explicitly support Xet.
    MODEL_HF_DISABLE_XET: bool = True
    MODEL_MODELSCOPE_ENDPOINT: str = ""
    MODEL_DISCOVERY_CACHE_TTL: int = 300
    MODEL_DISCOVERY_TIMEOUT: int = 8
    MODEL_INTEGRITY_TIMEOUT: int = 20
    MODEL_DOWNLOAD_CONCURRENCY: int = 2
    MODEL_VERIFY_CONCURRENCY: int = 1

    # Image domain: local OCI store for offline exports + registry browser cache
    IMAGE_STORE_PATH: str = "data/image-store"
    IMAGE_BUNDLE_CONCURRENCY: int = 1
    IMAGE_SYNC_CONCURRENCY: int = 3
    MANAGED_REGISTRIES: str = ""
    # Registry browser live discovery (Registry HTTP API v2: /v2/_catalog and
    # /v2/<repository>/tags/list). Only configured/known registry hosts are
    # contacted; a registry that does not expose these endpoints (Docker Hub,
    # Quay, GHCR, ...) is reported as a per-registry error and its known task
    # references stay visible.
    # Verify TLS certificates for the HTTPS attempt. Set false for registries
    # with self-signed certificates.
    REGISTRY_CATALOG_TLS_VERIFY: bool = True
    # After a transport-level HTTPS failure the catalog client always tries a
    # plain http:// fallback (loopback, private IP and local hostnames such as
    # .local/.internal/.test/single-label do so automatically). For hosts that
    # are NOT local/private that fallback stays anonymous. Set this to true to
    # explicitly allow registry credentials (Basic / Bearer token) to be sent
    # over plain http:// to such a public hostname as well (e.g. a public
    # hostname that only serves HTTP on an intranet).
    REGISTRY_CATALOG_INSECURE: bool = False
    # Connect / read timeouts (seconds) for catalog and tags/list requests.
    REGISTRY_CATALOG_CONNECT_TIMEOUT: float = 3.0
    REGISTRY_CATALOG_TIMEOUT: float = 8.0
    # Safety caps: at most this many repositories enumerated per registry and
    # this many tags stored per repository.
    REGISTRY_CATALOG_MAX_REPOSITORIES: int = 500
    REGISTRY_CATALOG_MAX_TAGS: int = 2000
    # Optional safety cap for repositories whose tags are fetched during one
    # refresh. 0 (default) = no extra cap beyond REGISTRY_CATALOG_MAX_REPOSITORIES;
    # discover_registry sorts repositories deterministically and refresh reports
    # tag_scanned_repositories / tag_skipped_repositories if a positive cap truncates.
    REGISTRY_CATALOG_MAX_TAG_REPOSITORIES: int = 0
    # Repository-name globs hidden from catalog browsing (comma/whitespace
    # separated; * and ? supported, * may cross /; case-insensitive). The
    # default mirrors Argus's Harbor default: hide buildkit/build-cache
    # repositories whose tags are content digests rather than pullable tags.
    # Set an empty string to disable filtering.
    REGISTRY_CATALOG_EXCLUDE_REPOSITORIES: str = "*/cache"
    # Page sizes requested via the Registry v2 `n` query parameter.
    REGISTRY_CATALOG_REPO_PAGE_SIZE: int = 100
    REGISTRY_CATALOG_TAG_PAGE_SIZE: int = 1000

    # Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # CORS (comma-separated origins or "*")
    CORS_ORIGINS: str = "*"

    # Security
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = 600

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS origins as a parsed list."""
        return parse_cors_origins(self.CORS_ORIGINS)

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
