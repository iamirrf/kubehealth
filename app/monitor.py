"""Pipeline monitor: fetch the mock pipeline status and write the reports.

The monitor polls the pipeline service (API_BASE_URL, default
http://localhost:8080) with retries, validates the payload shape, and
writes pipeline_report.json and pipeline_report.md for the current run.
"""

import os
import json
import requests
import time
from datetime import datetime
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from .schema_validator import validate_report

# Configuration
API_BASE_URL = os.getenv('API_BASE_URL', 'http://localhost:8080')
DEFAULT_TIMEOUT = 5  # seconds
RETRY_INTERVAL = 0.5  # seconds
MAX_RETRIES = 10  # Total time = MAX_RETRIES * RETRY_INTERVAL

def get_pipeline_status_with_retry():
    """Fetch the pipeline status payload, retrying transient failures.

    Two retry layers apply. The session adapter retries a single
    request up to 3 times with backoff on 429 and 5xx responses, and
    the loop around it makes up to MAX_RETRIES attempts, pausing
    RETRY_INTERVAL seconds between attempts but not after the final
    one. A non-200 response, a request error, and a body that is not
    valid JSON all count as a failed attempt. Returns the decoded
    status payload from the first 200 response, and raises Exception
    once every attempt has failed.
    """
    url = f"{API_BASE_URL}/mock/pipeline/status"

    # Set up retry strategy
    session = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    # Attempt to get status with retries
    for attempt in range(MAX_RETRIES):
        try:
            response = session.get(url, timeout=DEFAULT_TIMEOUT)
            if response.status_code == 200:
                return response.json()
            else:
                print(f"Attempt {attempt + 1}: Got status code {response.status_code}, retrying...")
        except requests.exceptions.RequestException as e:
            print(f"Attempt {attempt + 1}: Request failed: {str(e)}, retrying...")
        except ValueError as e:
            print(f"Attempt {attempt + 1}: Response was not valid JSON: {str(e)}, retrying...")

        # No pause after the final attempt: there is no next attempt to
        # wait for, so the failure below should surface right away.
        if attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_INTERVAL)

    raise Exception(f"Failed to fetch pipeline status after {MAX_RETRIES} attempts")

def generate_reports():
    """Generate JSON and Markdown reports based on pipeline status.

    Fetches the status with retries, names every missing required field
    in one error, validates the JSON report against the report schema,
    then writes both report files. Returns the JSON report dict.
    """
    try:
        # Fetch pipeline status
        pipeline_data = get_pipeline_status_with_retry()

        # Name every missing field in one clear error instead of letting a
        # bare KeyError surface partway through building the report.
        required_fields = (
            "total_jobs", "successful_jobs", "failed_jobs",
            "running_jobs", "pending_jobs", "jobs",
        )
        missing_fields = [field for field in required_fields if field not in pipeline_data]
        if missing_fields:
            raise Exception(
                "Pipeline status payload is missing required field(s): "
                + ", ".join(missing_fields)
            )

        # The summary counts must agree with each other and with the job
        # list beside them. Field by field validation cannot see a report
        # that contradicts itself, so check the agreement here, before any
        # report file is written, and name the disagreement.
        status_counts = {
            "successful_jobs": "success",
            "failed_jobs": "failed",
            "running_jobs": "running",
            "pending_jobs": "pending",
        }
        counted_total = sum(pipeline_data[field] for field in status_counts)
        if counted_total != pipeline_data["total_jobs"]:
            raise Exception(
                "Pipeline status counts do not add up: successful + failed "
                f"+ running + pending is {counted_total}, but total_jobs "
                f"is {pipeline_data['total_jobs']}"
            )
        for field, status in status_counts.items():
            in_list = sum(
                1 for job in pipeline_data["jobs"]
                if isinstance(job, dict) and job.get("status") == status
            )
            if in_list != pipeline_data[field]:
                raise Exception(
                    f"Pipeline status count for {field} is "
                    f"{pipeline_data[field]}, but the jobs list holds "
                    f"{in_list} job(s) with status '{status}'"
                )

        # Generate JSON report
        json_report = {
            "timestamp": datetime.now().isoformat(),
            "total_jobs": pipeline_data["total_jobs"],
            "successful_jobs": pipeline_data["successful_jobs"],
            "failed_jobs": pipeline_data["failed_jobs"],
            "running_jobs": pipeline_data["running_jobs"],
            "pending_jobs": pipeline_data["pending_jobs"],
            "jobs": pipeline_data["jobs"]
        }

        # Validate report against schema
        if not validate_report(json_report):
            raise Exception("Report validation failed against schema")

        # Save JSON report
        with open('pipeline_report.json', 'w') as f:
            json.dump(json_report, f, indent=2)

        # Generate Markdown report
        status_emojis = {
            "success": "✅",
            "failed": "❌",
            "running": "🔄",
            "pending": "⏳"
        }

        markdown_content = f"""# Pipeline Health Report

**Generated at:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## Summary
- **Total Jobs:** {json_report['total_jobs']}
- **Successful:** {json_report['successful_jobs']} {status_emojis['success']}
- **Failed:** {json_report['failed_jobs']} {status_emojis['failed']}
- **Running:** {json_report['running_jobs']} {status_emojis['running']}
- **Pending:** {json_report['pending_jobs']} {status_emojis['pending']}

## Job Details
"""

        for job in json_report['jobs']:
            # A job entry missing a display field still gets a line in the
            # report. One thin entry should not kill the whole run after
            # the JSON report has already been written and validated.
            job_name = job.get('name', 'unknown')
            job_status = job.get('status', 'unknown')
            job_duration = job.get('duration', '?')
            status_emoji = status_emojis.get(job_status, '❓')
            markdown_content += f"- **{job_name}**: {job_status} {status_emoji} (Duration: {job_duration}s)\n"

        # Save Markdown report
        with open('pipeline_report.md', 'w') as f:
            f.write(markdown_content)

        print("Reports generated successfully:")
        print("- JSON report: pipeline_report.json")
        print("- Markdown report: pipeline_report.md")
        print(f"- Total jobs: {json_report['total_jobs']}")
        print(f"- Failed jobs: {json_report['failed_jobs']}")

        return json_report

    except Exception as e:
        print(f"Error generating reports: {str(e)}")
        raise

def run_monitor():
    """Main function to run the monitoring process.

    Runs one report pass and returns its JSON report; a failure is
    printed and re-raised so the caller sees the run did not succeed.
    """
    print("Starting pipeline monitor...")
    try:
        report = generate_reports()
        return report
    except Exception as e:
        print(f"Monitor failed: {str(e)}")
        raise

if __name__ == "__main__":
    run_monitor()
