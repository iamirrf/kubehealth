"""Mock pipeline API for kubehealth.

This small Flask app stands in for a real OpenShift pipeline service so
the monitor in app/monitor.py has something honest to poll. It serves a
randomised pipeline status, a plain health check, and placeholder
metrics. The job counts in the status payload come from one shared
counter, _count_by_status, so the summary can never disagree with the
job list it ships beside it.
"""

import os
import random
from datetime import datetime
from flask import Flask, jsonify

def _env_int(name, default):
    """Read an integer environment setting, with a fallback.

    A malformed value used to raise ValueError while this module was
    still importing, so the service never started and the error pointed
    at the import machinery instead of the setting that was wrong. Now a
    bad value prints a warning naming it and the documented default
    takes over. Valid values behave exactly as before.
    """
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        print(f"Warning: {name}={raw!r} is not an integer, using the default {default}.")
        return default

# Set deterministic randomness
RANDOM_SEED = _env_int('RANDOM_SEED', 42)
random.seed(RANDOM_SEED)

app = Flask(__name__)

# Configuration
PORT = _env_int('PORT', 8080)
DEFAULT_TIMEOUT = 5  # seconds
RETRY_INTERVAL = 0.5  # seconds

def _count_by_status(jobs, status):
    """Count the jobs with the given status.

    A job entry with no status field counts for no status instead of
    raising KeyError and taking the whole status response down with it.
    """
    return len([j for j in jobs if j.get("status") == status])

@app.route('/mock/pipeline/status', methods=['GET'])
def get_pipeline_status():
    """Mock endpoint that simulates OpenShift pipeline results.

    Each call builds a fresh random set of jobs, so two calls rarely
    agree. That is the point: the monitor must cope with whatever
    counts and statuses the day brings.
    """
    try:
        # Simulate pipeline data with different statuses
        pipeline_jobs = [
            {
                "name": f"build-job-{i}",
                "status": random.choice(["success", "failed", "running", "pending"]),
                "timestamp": datetime.now().isoformat(),
                "duration": random.randint(30, 300),  # Duration in seconds
                "pipeline_type": random.choice(["build", "test", "deploy"])
            }
            for i in range(random.randint(5, 15))  # Random number of jobs between 5-15
        ]

        response_data = {
            "timestamp": datetime.now().isoformat(),
            "total_jobs": len(pipeline_jobs),
            "successful_jobs": _count_by_status(pipeline_jobs, "success"),
            "failed_jobs": _count_by_status(pipeline_jobs, "failed"),
            "running_jobs": _count_by_status(pipeline_jobs, "running"),
            "pending_jobs": _count_by_status(pipeline_jobs, "pending"),
            "jobs": pipeline_jobs
        }

        return jsonify(response_data), 200
    except Exception as e:
        app.logger.error(f"Error generating pipeline status: {str(e)}")
        return jsonify({"error": "Internal server error"}), 500

@app.route('/healthz', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({"status": "healthy", "timestamp": datetime.now().isoformat()}), 200

@app.route('/metrics', methods=['GET'])
def metrics():
    """Prometheus metrics endpoint.

    Placeholder values for now. The shape is the contract the monitor
    and any scraper can rely on while real counters are wired up.
    """
    # In a real implementation, this would return Prometheus-formatted metrics
    # For now, return basic metrics
    return jsonify({
        "timestamp": datetime.now().isoformat(),
        "metrics": {
            "total_requests": 0,
            "active_connections": 1,
            "cpu_usage": 0.1,
            "memory_usage": 0.2
        }
    }), 200

def _host():
    """The configured bind host, shared by every run path below."""
    return os.getenv('HOST', '0.0.0.0')  # Allow host to be configured via environment variable


def run_api():
    """Run the Flask application on the configured host and port."""
    app.run(host=_host(), port=PORT, debug=False)

if __name__ == '__main__':
    # Direct runs try the configured port first, then the next three
    # after it, so a busy local port does not stop a developer cold.
    # The list is built from PORT, so the default still tries 8080
    # then 8081 to 8083, and any other configured port falls forward
    # from itself instead of back to 8081. run_api above deliberately
    # does not share this fallback: it runs the configured port once
    # and lets a busy port fail.
    ports_to_try = [PORT + offset for offset in range(4)]
    host = _host()
    for port in ports_to_try:
        try:
            app.run(host=host, port=port, debug=False)
            break
        except OSError:
            if port == ports_to_try[-1]: # Last port in the list
                print(f"Could not bind to any of the ports: {ports_to_try}")
                exit(1)
            else:
                continue
