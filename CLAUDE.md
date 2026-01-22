# Kamiwaza Extensions

REPO: Extensions for Kamiwaza platform (apps, services, and tools)
AI_RESOURCES: @.ai/README.md

## Structure
- apps/{name}/: Multi-service applications
- services/{name}/: App Garden backend services
- tools/{name}/: MCP protocol servers
- scripts/: Automation (Python/Shell)
- build/: Generated registry (gitignored)

## Extension Requirements
METADATA: kamiwaza.json (name, version, risk_tier, env_defaults, optional: preview_image, kamiwaza_version)
DOCKER: Dockerfile, docker-compose.yml, docker-compose.appgarden.yml
MCP_TOOLS: Port 8000, path /mcp
REFERENCE: @.ai/rules/architecture.md

## Image Tagging
FORMAT: {version}[-stage] (no 'v' prefix)
DEV: 1.0.0-dev (local builds, CI)
STAGE: 1.0.0-stage (staging/QA)
PROD: 1.0.0 (production)
LATEST: Only created locally, never pushed

## Template Variables
USE_IN: kamiwaza.json env_defaults
AVAILABLE: {app_port}, {model_port}, {deployment_id}, {app_name}
SYSTEM: KAMIWAZA_APP_PORT, KAMIWAZA_MODEL_PORT, KAMIWAZA_DEPLOYMENT_ID

## Commands
```bash
# Create
make new TYPE={app|service|tool} NAME={name}

# CI/Release Pipeline (in order)
make build TYPE={type} NAME={name}    # Creates {version}-dev images
make test TYPE={type} NAME={name}
make sync-compose
make validate
make build-registry
make push TYPE={type} NAME={name}     # Verifies + pushes (use BUILD=1 to build first)

# Publishing (Combined: Registry + Images)
make publish                                    # Publish to dev (default)
make publish STAGE=stage                        # Publish to staging
make publish STAGE=prod                         # Publish to production
make publish-dry-run STAGE=prod                 # Show what would be published

# Stage-Based Publishing (Docker Images Only)
make push TYPE={type} NAME={name}               # Push to dev (default: version-dev)
STAGE=stage make push TYPE={type} NAME={name}  # Push to stage (version-stage)
STAGE=prod make push TYPE={type} NAME={name}   # Push to prod (version)

# Registry Publishing (Registry Files Only)
make publish-registry                           # Safe upsert to dev with locking/backup
make publish-registry STAGE=prod                # Safe upsert to production
make publish-registry DRY_RUN=1                 # Show merge simulation (no changes)
make publish-registry STAGE=dev TYPE=app NAME=foo FORCE=1  # Force specific extension (dev only)
make remove-publish-lock STAGE=dev              # Remove registry lock for a stage
make download-registry STAGE=dev                # Download current remote registry
make publish-registry-direct                    # Legacy direct S3 sync (no checks)

# Push to Running Kamiwaza Instance
make kamiwaza-push TYPE={app|service|tool} NAME={name}  # Push template to Kamiwaza instance
make kamiwaza-push TYPE=app NAME={name} TEMPLATE_ID={uuid}  # Update existing template

# Local Testing
cd {path} && docker-compose up --build
```

PIPELINE: @.ai/rules/development-lifecycle.md

## Common Tasks
CREATE_APP: @.ai/prompts/new-app.md
CREATE_TOOL: @.ai/prompts/new-tool.md
CREATE_SERVICE: @.ai/prompts/new-service.md
ADD_ENDPOINT: @.ai/prompts/add-endpoint.md
VALIDATE: @.ai/prompts/validate-extension.md
WRITE_TESTS: @.ai/prompts/write-tests.md

## Development Rules
ARCHITECTURE: @.ai/rules/architecture.md
PYTHON: @.ai/rules/python-standards.md
LIFECYCLE: @.ai/rules/development-lifecycle.md
TESTING: @.ai/rules/testing.md
STYLE: @.ai/rules/style.md
TOOLS: @.ai/rules/tool-usage.md

## Patterns
APP_PATTERNS: @.ai/knowledge/successful/app-patterns.md
MCP_PATTERNS: @.ai/knowledge/successful/mcp-patterns.md
DOCKER_ISSUES: @.ai/knowledge/failures/docker-gotchas.md
APPGARDEN_LIMITS: @.ai/knowledge/failures/appgarden-limits.md

## Validation Rules
NO_HOST_PORTS: ports: ["8000"] not "8000:8000"
NO_BIND_MOUNTS: volumes: ["data:/app/data"] not "./data:/app/data"
RESOURCE_LIMITS: deploy.resources.limits required
HEALTH_CHECK: @app.get("/health") required (apps only)
PREVIEW_IMAGE: If specified, must be relative path to existing image file (.png, .jpg, .webp, .gif, .svg)
KAMIWAZA_VERSION: If specified, must be valid semver constraint (e.g., ">=0.8.0", ">=0.8.0,<1.0.0")

## Environment Setup
KAMIWAZA_LLM: OPENAI_BASE_URL=${KAMIWAZA_ENDPOINT:-http://host.docker.internal:8080}
API_KEY: OPENAI_API_KEY=${OPENAI_API_KEY:-not-needed-kamiwaza}
EXTRA_HOSTS: host.docker.internal:host-gateway
REGISTRY_PROFILES: AWS_PROFILE_DEV/STAGE/PROD in .env (see .env.example)

## Quick Reference
LIST: make list
VALIDATE_ALL: make validate
BUILD_ALL: make build-all
TEST_ALL: make test-all
CI_CHECKS: make ci-validate
- our infra runs on docker, not kubernetes.
- don't build or start apps/services/tools/containers
