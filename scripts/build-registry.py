#!/usr/bin/env python3
"""
Build registry files (apps.json and tools.json) from extension metadata.

This script scans apps/, services/, and tools/ directories, reads their
kamiwaza.json metadata files and docker-compose.appgarden.yml files, and
generates the consolidated registry files needed by Kamiwaza. Services are
published into apps.json (App Garden) alongside apps.

Supports both v2 (new default) and legacy (default) catalog formats:
- v2: garden/v2/ with kamiwaza_version constraints and images/ folder
- legacy: garden/default/ with app-garden-images/ folder (no version constraints)
"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any


def get_repo_version() -> str:
    """Get repository format version from CLI args or environment, defaulting to v2."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--repo-version",
        default=os.environ.get("REPO_VERSION", "v2"),
        help="Repository format version: v2 (default) or v1 (legacy)",
    )
    args, _ = parser.parse_known_args()
    return args.repo_version


def get_stage() -> str:
    """Get deployment stage from CLI args or environment, defaulting to dev."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--stage",
        default=os.environ.get("STAGE", "dev"),
        choices=["dev", "stage", "prod"],
        help="Deployment stage: dev (default), stage, or prod",
    )
    args, _ = parser.parse_known_args()
    return args.stage


# Repository version determines paths and JSON format
REPO_VERSION = get_repo_version()
STAGE = get_stage()
# Map REPO_VERSION to directory name: v1 → "default", v2 → "v2"
GARDEN_DIR_NAME = "default" if REPO_VERSION == "v1" else "v2"
PUBLIC_BASE_PATH = f"/garden/{GARDEN_DIR_NAME}"
# v2 uses "images/", v1 uses "app-garden-images/"
IMAGES_DIR_NAME = "images" if REPO_VERSION == "v2" else "app-garden-images"


def ensure_public_path(asset_path: str) -> str:
    """Ensure assets resolve under the public Garden path."""
    if not asset_path:
        return asset_path

    if asset_path.startswith(("http://", "https://")):
        return asset_path

    if asset_path.startswith(PUBLIC_BASE_PATH):
        return asset_path

    # For v2, use relative paths (images/name.png)
    # For legacy, use absolute paths (/app-garden-images/name.png)
    if REPO_VERSION == "v2":
        # Extract just the filename and use relative path
        filename = Path(asset_path).name
        return f"{IMAGES_DIR_NAME}/{filename}"
    else:
        # Legacy: absolute path under garden/default
        if asset_path.startswith("/"):
            return f"{PUBLIC_BASE_PATH}{asset_path}"
        return f"{PUBLIC_BASE_PATH}/{asset_path.lstrip('/')}"


def load_json_file(file_path: Path) -> dict[str, Any]:
    """Load and parse a JSON file."""
    try:
        with open(file_path) as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error parsing {file_path}: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error reading {file_path}: {e}")
        sys.exit(1)


def load_compose_file(compose_path: Path) -> str:
    """Load docker-compose file as a string."""
    try:
        with open(compose_path) as f:
            return f.read()
    except Exception as e:
        print(f"Error reading {compose_path}: {e}")
        return ""


def extract_docker_images(compose_content: str) -> list[str]:
    """Extract all Docker image references from docker-compose content."""
    import yaml

    images = []
    try:
        data = yaml.safe_load(compose_content)
        if data and "services" in data:
            for service, config in data["services"].items():
                if config and "image" in config:
                    images.append(config["image"])
    except Exception as e:
        print(f"Warning: Could not extract images from compose content: {e}")

    return images


def transform_image_tag_for_stage(image: str, stage: str) -> str:
    """Add stage suffix to kamiwazaai images for non-prod stages.

    Only transforms images in the kamiwazaai namespace.
    - dev: kamiwazaai/app:v1.0.0 -> kamiwazaai/app:v1.0.0-dev
    - stage: kamiwazaai/app:v1.0.0 -> kamiwazaai/app:v1.0.0-stage
    - prod: no change
    """
    if not image.startswith("kamiwazaai/"):
        return image  # Don't modify external images (postgres, redis, etc.)

    if stage == "prod":
        return image  # No suffix for prod

    # Split image:tag and add suffix
    if ":" in image:
        name, tag = image.rsplit(":", 1)
        return f"{name}:{tag}-{stage}"
    else:
        # No tag specified, add stage as suffix
        return f"{image}:{stage}"


def transform_compose_for_stage(compose_content: str, stage: str) -> str:
    """Transform image tags in compose YAML content for the given stage."""
    import yaml

    if stage == "prod":
        return compose_content  # No transformation needed for prod

    try:
        data = yaml.safe_load(compose_content)
        if data and "services" in data:
            for service, config in data["services"].items():
                if config and "image" in config:
                    config["image"] = transform_image_tag_for_stage(config["image"], stage)
        return yaml.dump(data, default_flow_style=False, sort_keys=False)
    except Exception as e:
        print(f"Warning: Could not transform compose content for stage: {e}")
        return compose_content


def process_app(app_path: Path) -> dict[str, Any]:
    """Process an app directory and return its registry entry."""
    metadata_path = app_path / "kamiwaza.json"

    if not metadata_path.exists():
        print(f"Warning: No kamiwaza.json found in {app_path}")
        return None

    metadata = load_json_file(metadata_path)

    # Require docker-compose.appgarden.yml for registry artifacts
    compose_path = app_path / "docker-compose.appgarden.yml"
    if not compose_path.exists():
        print(f"Error: {app_path} is missing docker-compose.appgarden.yml (required)")
        sys.exit(1)

    compose_content = load_compose_file(compose_path)
    if not compose_content.strip():
        print(f"Error: {compose_path} is empty")
        sys.exit(1)

    # Transform image tags for the target stage
    transformed_compose = transform_compose_for_stage(compose_content, STAGE)
    metadata["compose_yml"] = transformed_compose

    # Extract Docker images from transformed compose content
    metadata["docker_images"] = extract_docker_images(transformed_compose)

    # Remove internal fields that shouldn't be in the registry
    metadata.pop("compose_yml_file", None)
    metadata["_compose_filename"] = (
        f"{metadata.get('name', app_path.name)}.appgarden.yml"
    )
    metadata["_compose_content"] = compose_content

    return metadata


def process_service(service_path: Path) -> dict[str, Any]:
    """Process a service directory and return its registry entry."""
    metadata = process_app(service_path)
    if metadata:
        metadata.setdefault("template_type", "service")
    return metadata


def process_tool(tool_path: Path) -> dict[str, Any]:
    """Process a tool directory and return its registry entry."""
    metadata_path = tool_path / "kamiwaza.json"

    if not metadata_path.exists():
        print(f"Warning: No kamiwaza.json found in {tool_path}")
        return None

    metadata = load_json_file(metadata_path)

    # For tools, compose_yml might be optional if they just use image
    compose_path = tool_path / "docker-compose.appgarden.yml"
    if not compose_path.exists():
        compose_path = tool_path / "docker-compose.yml"

    if compose_path.exists():
        compose_content = load_compose_file(compose_path)
        # Transform image tags for the target stage
        transformed_compose = transform_compose_for_stage(compose_content, STAGE)
        metadata["compose_yml"] = transformed_compose
        # Extract Docker images from transformed compose content
        metadata["docker_images"] = extract_docker_images(transformed_compose)
    elif "image" in metadata:
        # Tool has a single image defined in metadata
        # Transform the image tag for the target stage
        metadata["docker_images"] = [transform_image_tag_for_stage(metadata["image"], STAGE)]
        metadata["image"] = transform_image_tag_for_stage(metadata["image"], STAGE)
    else:
        print(
            f"Warning: Tool {tool_path} has neither docker-compose file nor image field"
        )
        metadata["docker_images"] = []

    # Remove internal fields
    metadata.pop("compose_yml_file", None)

    return metadata


def scan_extensions(
    base_path: Path, extension_type: str
) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    """Scan all extensions of a given type and return entries and paths."""
    extensions = []
    extension_paths = {}
    extensions_path = base_path / extension_type

    if not extensions_path.exists():
        print(f"Warning: {extensions_path} directory not found")
        return extensions, extension_paths

    for item in sorted(extensions_path.iterdir()):
        if item.is_dir() and not item.name.startswith("."):
            print(f"Processing {extension_type}/{item.name}...")

            if extension_type == "apps":
                entry = process_app(item)
            elif extension_type == "services":
                entry = process_service(item)
            else:
                entry = process_tool(item)

            if entry:
                # Store extension directory name for image copying
                entry["_extension_name"] = item.name
                extension_paths[item.name] = item
                extensions.append(entry)

    return extensions, extension_paths


def validate_registry_entry(entry: dict[str, Any], entry_type: str) -> list[str]:
    """Validate a registry entry and return list of errors."""
    errors = []

    # Common required fields
    required_fields = ["name", "version", "description", "source_type", "visibility"]

    if entry_type == "tool":
        # Tools need either image or compose_yml
        if "image" not in entry and "compose_yml" not in entry:
            errors.append(
                f"{entry.get('name', 'Unknown')}: Must have either 'image' or 'compose_yml'"
            )
    else:
        # Apps need compose_yml
        if "compose_yml" not in entry:
            errors.append(f"{entry.get('name', 'Unknown')}: Missing 'compose_yml'")
        if entry_type == "service":
            template_type = entry.get("template_type")
            if template_type:
                normalized = str(template_type).strip().lower()
                if normalized.endswith("s"):
                    normalized = normalized[:-1]
                if normalized != "service":
                    errors.append(
                        f"{entry.get('name', 'Unknown')}: template_type must be 'service'"
                    )

    for field in required_fields:
        if field not in entry:
            errors.append(
                f"{entry.get('name', 'Unknown')}: Missing required field '{field}'"
            )

    # Validate risk_tier
    if "risk_tier" in entry:
        if not isinstance(entry["risk_tier"], int) or entry["risk_tier"] not in [
            0,
            1,
            2,
        ]:
            errors.append(
                f"{entry.get('name', 'Unknown')}: risk_tier must be 0, 1, or 2"
            )

    return errors


def validate_duplicate_preview_images(apps: list[dict], tools: list[dict]) -> list[str]:
    """Check for duplicate preview_image values across all extensions."""
    errors = []
    preview_images = {}

    for entry in apps + tools:
        preview_image = entry.get("preview_image")
        if preview_image and preview_image != "null":
            if preview_image in preview_images:
                errors.append(
                    f"Duplicate preview_image '{preview_image}' found in "
                    f"'{entry.get('name')}' and '{preview_images[preview_image]}'"
                )
            else:
                preview_images[preview_image] = entry.get("name")

    return errors


def copy_preview_images(
    extensions: list[dict], extension_paths: dict[str, Path], images_dir: Path
) -> None:
    """Copy preview images into the appropriate images directory."""
    for entry in extensions:
        preview_image = entry.get("preview_image")
        if not preview_image or preview_image == "null":
            continue

        # Extract filename from path (e.g., "/app-garden-images/ai-chatbot.png" -> "ai-chatbot.png")
        try:
            image_filename = Path(preview_image).name
        except Exception:
            print(
                f"Warning: Invalid preview_image path '{preview_image}' in {entry.get('name')}"
            )
            continue

        # Get the extension's source directory
        extension_name = entry.get("_extension_name")
        if not extension_name or extension_name not in extension_paths:
            print(f"Warning: Cannot find source directory for {entry.get('name')}")
            continue

        extension_dir = extension_paths[extension_name]

        # Search for the image file in the extension directory
        source_image = extension_dir / image_filename
        if not source_image.exists():
            # Try common fallback names
            for fallback in ["icon.png", "logo.png", "preview.png", "icon.svg"]:
                fallback_path = extension_dir / fallback
                if fallback_path.exists():
                    source_image = fallback_path
                    break

        if not source_image.exists():
            print(
                f"Warning: Preview image '{image_filename}' not found for {entry.get('name')} in {extension_dir}"
            )
            continue

        # Copy to build/garden/default/app-garden-images/
        dest_image = images_dir / image_filename
        try:
            shutil.copy2(source_image, dest_image)
            print(f"  Copied {source_image.name} for {entry.get('name')}")
        except Exception as e:
            print(f"Warning: Failed to copy {source_image} to {dest_image}: {e}")


def main():
    """Main entry point."""
    # Get the repository root
    script_dir = Path(__file__).parent
    repo_root = script_dir.parent

    # Create build directory structure
    build_dir = repo_root / "build"

    # Clean and recreate the entire build directory (ephemeral working directory)
    if build_dir.exists():
        shutil.rmtree(build_dir)

    build_dir.mkdir(parents=True, exist_ok=True)

    # Create registry directory structure using versioned path
    registry_root = build_dir / "kamiwaza-extension-registry"
    registry_root.mkdir(parents=True, exist_ok=True)
    garden_root = registry_root / "garden" / GARDEN_DIR_NAME
    garden_root.mkdir(parents=True, exist_ok=True)

    print(f"Building extension registry files (stage: {STAGE}, repo version: {REPO_VERSION}, path: garden/{GARDEN_DIR_NAME})...")
    print("=" * 50)

    # Process apps
    print("\nProcessing apps...")
    apps, app_paths = scan_extensions(repo_root, "apps")

    # Process services
    print("\nProcessing services...")
    services, service_paths = scan_extensions(repo_root, "services")

    # Process tools
    print("\nProcessing tools...")
    tools, tool_paths = scan_extensions(repo_root, "tools")

    # Combine paths for image copying
    all_extension_paths = {**app_paths, **service_paths, **tool_paths}

    # Validate all entries
    print("\nValidating entries...")
    all_errors = []

    for app in apps:
        errors = validate_registry_entry(app, "app")
        all_errors.extend(errors)

    for service in services:
        errors = validate_registry_entry(service, "service")
        all_errors.extend(errors)

    for tool in tools:
        errors = validate_registry_entry(tool, "tool")
        all_errors.extend(errors)

    # Validate unique preview_image values
    preview_errors = validate_duplicate_preview_images(apps + services, tools)
    all_errors.extend(preview_errors)

    if all_errors:
        print("\nValidation errors found:")
        for error in all_errors:
            print(f"  - {error}")
        sys.exit(1)

    # Create images directory and copy preview images
    # v2 uses "images/", legacy uses "app-garden-images/"
    images_dir = garden_root / IMAGES_DIR_NAME
    images_dir.mkdir(parents=True, exist_ok=True)

    print("\nCopying preview images...")
    garden_apps = apps + services
    copy_preview_images(garden_apps + tools, all_extension_paths, images_dir)

    # Prepare build output directories
    apps_file = garden_root / "apps.json"
    tools_file = garden_root / "tools.json"

    # Clean up internal fields from apps and services
    for app in garden_apps:
        app.pop("_compose_filename", None)
        app.pop("_compose_content", None)
        app.pop("_extension_name", None)
        preview_image = app.get("preview_image")
        if preview_image and preview_image != "null":
            app["preview_image"] = ensure_public_path(preview_image)
        # For legacy builds, remove kamiwaza_version field
        if REPO_VERSION != "v2":
            app.pop("kamiwaza_version", None)

    for tool in tools:
        tool.pop("_extension_name", None)
        preview_image = tool.get("preview_image")
        if preview_image and preview_image != "null":
            tool["preview_image"] = ensure_public_path(preview_image)
        # For legacy builds, remove kamiwaza_version field
        if REPO_VERSION != "v2":
            tool.pop("kamiwaza_version", None)

    with open(apps_file, "w") as f:
        json.dump(garden_apps, f, indent=2)

    with open(tools_file, "w") as f:
        json.dump(tools, f, indent=2)

    print("\nSuccessfully generated:")
    print(
        f"  - {apps_file} ({len(apps)} apps, {len(services)} services)"
    )
    print(f"  - {tools_file} ({len(tools)} tools)")

    # Copy helper files to registry root
    print("\nCopying helper files...")
    helper_files = [
        ("package-setup.sh", True),
        ("PACKAGE-README.md", False),
        ("serve-registry.py", True),
        ("kamiwaza-registry.env.template", False),
    ]

    for filename, executable in helper_files:
        src = script_dir / filename
        if filename == "PACKAGE-README.md":
            dst = registry_root / "README.md"
        else:
            dst = registry_root / filename

        if src.exists():
            shutil.copy2(src, dst)
            if executable:
                dst.chmod(0o755)
            print(f"  Copied {filename}")
        else:
            print(f"  Warning: {filename} not found")

    # Add build directory to .gitignore if not already there
    gitignore_path = repo_root / ".gitignore"
    if gitignore_path.exists():
        with open(gitignore_path) as f:
            gitignore_content = f.read()

        if "build/" not in gitignore_content:
            print("\nAdding build/ to .gitignore...")
            with open(gitignore_path, "a") as f:
                f.write("\n# Generated registry files\nbuild/\n")


if __name__ == "__main__":
    main()
