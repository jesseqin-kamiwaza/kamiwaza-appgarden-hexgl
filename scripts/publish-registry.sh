#!/bin/bash
#
# Publish extension registry files to CDN
#
# This script uploads the built registry files (apps.json, tools.json, images/)
# to the appropriate CDN endpoint based on the deployment stage.
#
# Stage-based endpoints:
#   - dev:   https://dev-info.kamiwaza.ai/garden/{version}/
#   - stage: https://stage-info.kamiwaza.ai/garden/{version}/
#   - prod:  https://info.kamiwaza.ai/garden/{version}/
#
# Supported upload methods:
#   - s3:    AWS S3 or S3-compatible storage (default)
#   - r2:    Cloudflare R2
#   - local: Copy to local directory (for testing)
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[0;33m'
NC='\033[0m'

# Default values
DRY_RUN=false
STAGE="${STAGE:-dev}"
REPO_VERSION="${REPO_VERSION:-v2}"
UPLOAD_METHOD="${UPLOAD_METHOD:-s3}"

# S3/R2 configuration (set via environment)
# Support per-stage bucket names: KAMIWAZA_REGISTRY_BUCKET_DEV, _STAGE, _PROD
# Falls back to KAMIWAZA_REGISTRY_BUCKET if stage-specific not set
_get_bucket_for_stage() {
    local stage="$1"
    local stage_upper
    stage_upper=$(echo "$stage" | tr '[:lower:]' '[:upper:]')
    local stage_var="KAMIWAZA_REGISTRY_BUCKET_${stage_upper}"
    local stage_bucket="${!stage_var:-}"

    if [[ -n "$stage_bucket" ]]; then
        echo "$stage_bucket"
    else
        echo "${KAMIWAZA_REGISTRY_BUCKET:-}"
    fi
}

S3_REGION="${KAMIWAZA_REGISTRY_REGION:-us-east-1}"
S3_ENDPOINT="${KAMIWAZA_REGISTRY_ENDPOINT:-}"  # For R2 or custom S3

# Local upload configuration
LOCAL_OUTPUT_DIR="${LOCAL_OUTPUT_DIR:-}"

usage() {
    cat << EOF
Usage: $0 [OPTIONS]

Publish extension registry files to CDN.

Options:
  -d, --dry-run           Show what would be done without uploading
  -s, --stage STAGE       Deployment stage: dev, stage, prod (default: dev)
  -v, --repo-version VER  Repository version: v1 or v2 (default: v2)
  -m, --method METHOD     Upload method: s3, r2, local (default: s3)
  -h, --help              Show this help message

Environment Variables:
  STAGE                       Same as --stage
  REPO_VERSION                Same as --repo-version
  UPLOAD_METHOD               Same as --method
  KAMIWAZA_REGISTRY_BUCKET    S3/R2 bucket name (fallback if stage-specific not set)
  KAMIWAZA_REGISTRY_BUCKET_DEV   Bucket for dev stage
  KAMIWAZA_REGISTRY_BUCKET_STAGE Bucket for stage stage
  KAMIWAZA_REGISTRY_BUCKET_PROD  Bucket for prod stage
  KAMIWAZA_REGISTRY_REGION    AWS region (default: us-east-1)
  KAMIWAZA_REGISTRY_ENDPOINT  Custom S3 endpoint (for R2/MinIO)
  AWS_PROFILE_DEV             AWS CLI profile for dev stage
  AWS_PROFILE_STAGE           AWS CLI profile for stage stage
  AWS_PROFILE_PROD            AWS CLI profile for prod stage
  LOCAL_OUTPUT_DIR            Local directory for 'local' upload method

Stage Endpoints:
  dev:   dev-info.kamiwaza.ai
  stage: stage-info.kamiwaza.ai
  prod:  info.kamiwaza.ai

Examples:
  # Dry run
  $0 --dry-run

  # Publish to dev stage (default)
  $0

  # Publish to production
  $0 --stage prod

  # Publish v1 (legacy) registry
  $0 --repo-version v1

  # Local copy for testing
  $0 --method local

  # Publish to R2 using per-stage profile
  $0 --stage prod
EOF
    exit 0
}

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -d|--dry-run)
            DRY_RUN=true
            shift
            ;;
        -s|--stage)
            STAGE="$2"
            shift 2
            ;;
        -v|--repo-version)
            REPO_VERSION="$2"
            shift 2
            ;;
        -m|--method)
            UPLOAD_METHOD="$2"
            shift 2
            ;;
        -h|--help)
            usage
            ;;
        *)
            echo -e "${RED}Unknown option: $1${NC}"
            usage
            ;;
    esac
done

# Configure AWS profile based on stage (required for s3/r2 uploads)
configure_aws_profile() {
    if [[ "$UPLOAD_METHOD" == "local" ]]; then
        return 0
    fi

    local stage_upper
    stage_upper=$(echo "$STAGE" | tr '[:lower:]' '[:upper:]')
    local profile_var="AWS_PROFILE_${stage_upper}"
    local stage_profile="${!profile_var:-}"

    if [[ -z "$stage_profile" ]]; then
        echo -e "${RED}Error: ${profile_var} is not set for stage '${STAGE}'.${NC}"
        exit 1
    fi

    export AWS_PROFILE="$stage_profile"
}

# Validate stage
case "$STAGE" in
    dev|stage|prod)
        ;;
    *)
        echo -e "${RED}Error: Invalid stage '$STAGE'. Must be: dev, stage, or prod${NC}"
        exit 1
        ;;
esac

# Resolve bucket for stage (after args parsed, so --stage takes effect)
S3_BUCKET="$(_get_bucket_for_stage "$STAGE")"

# Validate repo version
case "$REPO_VERSION" in
    v1|v2)
        ;;
    *)
        echo -e "${RED}Error: Invalid repo version '$REPO_VERSION'. Must be: v1 or v2${NC}"
        exit 1
        ;;
esac

# Map REPO_VERSION to directory name
get_garden_dir_name() {
    if [[ "$REPO_VERSION" == "v1" ]]; then
        echo "default"
    else
        echo "v2"
    fi
}

# Get the full S3 key prefix
# Each stage has its own bucket, so no stage prefix needed in the path
get_s3_prefix() {
    local garden_dir=$(get_garden_dir_name)
    echo "garden/${garden_dir}"
}

# Upload using AWS S3 CLI
upload_s3() {
    local source_dir=$1
    local s3_prefix=$(get_s3_prefix)

    if [[ -z "$S3_BUCKET" ]]; then
        local stage_upper
        stage_upper=$(echo "$STAGE" | tr '[:lower:]' '[:upper:]')
        echo -e "${RED}Error: No bucket configured for stage '$STAGE'${NC}"
        echo -e "${RED}Set KAMIWAZA_REGISTRY_BUCKET_${stage_upper} or KAMIWAZA_REGISTRY_BUCKET${NC}"
        exit 1
    fi

    local s3_url="s3://${S3_BUCKET}/${s3_prefix}"
    local endpoint_arg=""

    if [[ -n "$S3_ENDPOINT" ]]; then
        endpoint_arg="--endpoint-url $S3_ENDPOINT"
    fi

    echo -e "${BLUE}Uploading to ${s3_url}${NC}"

    if [[ "$DRY_RUN" == "true" ]]; then
        echo "  [DRY RUN] aws s3 sync ${source_dir}/ ${s3_url}/ ${endpoint_arg} --exclude \"docker-images/*\" --delete"
    else
        # Exclude docker-images folder (images are pushed to Docker Hub separately)
        # shellcheck disable=SC2086
        aws s3 sync "${source_dir}/" "${s3_url}/" ${endpoint_arg} --exclude "docker-images/*" --delete
        echo -e "${GREEN}✓ Upload complete${NC}"
    fi
}

# Upload using Cloudflare R2 (via wrangler or S3 API)
upload_r2() {
    # R2 uses S3-compatible API
    if [[ -z "$S3_ENDPOINT" ]]; then
        S3_ENDPOINT="https://${KAMIWAZA_REGISTRY_ACCOUNT_ID:-}.r2.cloudflarestorage.com"
    fi
    upload_s3 "$1"
}

# Copy to local directory
upload_local() {
    local source_dir=$1
    local garden_dir=$(get_garden_dir_name)

    if [[ -z "$LOCAL_OUTPUT_DIR" ]]; then
        LOCAL_OUTPUT_DIR="${REPO_ROOT}/dist/registry"
    fi

    local dest_dir="${LOCAL_OUTPUT_DIR}/garden/${garden_dir}"

    echo -e "${BLUE}Copying to ${dest_dir}${NC}"

    if [[ "$DRY_RUN" == "true" ]]; then
        echo "  [DRY RUN] mkdir -p ${dest_dir}"
        echo "  [DRY RUN] rsync -av --delete ${source_dir}/ ${dest_dir}/"
    else
        mkdir -p "${dest_dir}"
        rsync -av --delete "${source_dir}/" "${dest_dir}/"
        echo -e "${GREEN}✓ Copy complete${NC}"
    fi
}

# Main function
main() {
    local garden_dir=$(get_garden_dir_name)
    local registry_dir="${REPO_ROOT}/build/kamiwaza-extension-registry/garden/${garden_dir}"

    configure_aws_profile

    echo "Publishing Extension Registry"
    echo "============================="
    echo -e "Stage:        ${BLUE}${STAGE}${NC}"
    echo -e "Repo Version: ${BLUE}${REPO_VERSION}${NC} (directory: ${garden_dir})"
    echo -e "Method:       ${BLUE}${UPLOAD_METHOD}${NC}"
    echo ""

    # Check registry exists
    if [[ ! -d "$registry_dir" ]]; then
        echo -e "${RED}Error: Registry not found at ${registry_dir}${NC}"
        echo "Run 'make build-registry STAGE=${STAGE} REPO_VERSION=${REPO_VERSION}' first."
        exit 1
    fi

    # Check required files
    if [[ ! -f "${registry_dir}/apps.json" ]] || [[ ! -f "${registry_dir}/tools.json" ]]; then
        echo -e "${RED}Error: apps.json or tools.json not found in ${registry_dir}${NC}"
        exit 1
    fi

    # Show what will be uploaded
    local app_count=$(python3 -c "import json; print(len(json.load(open('${registry_dir}/apps.json'))))" 2>/dev/null || echo "?")
    local tool_count=$(python3 -c "import json; print(len(json.load(open('${registry_dir}/tools.json'))))" 2>/dev/null || echo "?")
    echo "Registry contents:"
    echo "  - ${app_count} apps"
    echo "  - ${tool_count} tools"
    echo ""

    if [[ "$DRY_RUN" == "true" ]]; then
        echo -e "${YELLOW}DRY RUN MODE - No files will be uploaded${NC}"
        echo ""
    fi

    # Upload based on method
    case "$UPLOAD_METHOD" in
        s3)
            upload_s3 "$registry_dir"
            ;;
        r2)
            upload_r2 "$registry_dir"
            ;;
        local)
            upload_local "$registry_dir"
            ;;
        *)
            echo -e "${RED}Error: Unknown upload method '${UPLOAD_METHOD}'${NC}"
            exit 1
            ;;
    esac

    echo ""
    echo -e "${GREEN}✓ Registry publishing complete${NC}"

    # Show where it's available
    case "$STAGE" in
        dev)
            echo "  URL: https://dev-info.kamiwaza.ai/garden/${garden_dir}/"
            ;;
        stage)
            echo "  URL: https://stage-info.kamiwaza.ai/garden/${garden_dir}/"
            ;;
        prod)
            echo "  URL: https://info.kamiwaza.ai/garden/${garden_dir}/"
            ;;
    esac
}

main
