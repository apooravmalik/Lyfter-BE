# Dockerfile

# --- Stage 1: Build Environment ---
FROM python:3.11-slim as builder

# Set environment variables
ENV PYTHONUNBUFFERED 1
ENV APP_HOME /app

# Create app directory and set as working directory
RUN mkdir $APP_HOME
WORKDIR $APP_HOME

# Install system dependencies needed for some Python packages (optional but safer)
# Example: RUN apt-get update && apt-get install -y --no-install-recommends gcc libc-dev

# Install dependencies
COPY requirements.txt .

# *** CRITICAL FIX: Ensure full Uvicorn install in the builder stage ***
# We use 'pip install' here.
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code *after* dependencies are installed
COPY . $APP_HOME

# --- Stage 2: Runtime Environment ---
FROM python:3.11-slim

ENV PYTHONUNBUFFERED 1
ENV APP_HOME /app
WORKDIR $APP_HOME

# Copy only the application code and the installed environment from the builder stage.
# We copy the entire site-packages directory to ensure all executables are found.
# NOTE: This assumes a standard pip install location. 
# A simpler and more common fix is ensuring pip is available and running a minimal reinstall, 
# or copying the environment path itself.

# A more robust fix is often just making sure the installation environment is complete.
# Let's try simplifying the copy, ensuring we grab the Python environment itself:
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder $APP_HOME $APP_HOME


# Expose the port (FastAPI default)
EXPOSE 8000

# Set the command to run the FastAPI application
# Now that uvicorn is copied to /usr/local/bin, this should work.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]