.PHONY: up down logs test

# Use 'docker compose' (or 'docker-compose' for older versions)
COMPOSE := docker compose

# Start the stack, rebuild the image, and run in detached mode
up:
	@echo "Starting the application stack..."
	$(COMPOSE) up -d --build

# Stop and remove containers, networks, and volumes
down:
	@echo "Stopping and removing the application stack..."
	$(COMPOSE) down -v

# Follow logs for the 'api' service
logs:
	@echo "Following logs for the 'api' service..."
	$(COMPOSE) logs -f api

# Run tests
test:
	@echo "Running tests..."
	$(COMPOSE) run --rm api make test-in-container

# Internal target for running tests inside the container, needed by "make test"
test-in-container:
	pytest tests/