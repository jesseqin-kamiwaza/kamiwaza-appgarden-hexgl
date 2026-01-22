# discovery.mk - Extension discovery commands
#
# Commands for listing and discovering extensions

ifndef _DISCOVERY_MK_
_DISCOVERY_MK_ := 1

# ==============================================================================
# Extension Discovery
# ==============================================================================

.PHONY: list
list: ## List all extensions
	@./scripts/discover-extensions.sh

.PHONY: list-apps
list-apps: ## List all apps
	@./scripts/discover-extensions.sh apps

.PHONY: list-tools
list-tools: ## List all tools
	@./scripts/discover-extensions.sh tools

.PHONY: list-services
list-services: ## List all services
	@./scripts/discover-extensions.sh services

endif # _DISCOVERY_MK_
