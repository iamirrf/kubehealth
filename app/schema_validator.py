"""Schema validation for kubehealth pipeline reports.

The schema in this module is the contract monitor.py writes against:
a report timestamp, the five job counts, and one entry per job with
its name, status, timestamp, duration, and pipeline type. Callers get
a plain True or False back; the reason for a failure is printed, not
raised, so a bad report never takes the caller down with it.
"""

import json
from datetime import datetime

from jsonschema import FormatChecker, SchemaError, ValidationError, validate

# The report contract the monitor writes against. Every count is a
# non-negative integer, the four status counts sit beside the job list
# they summarise, and each job carries the five fields the reports
# print. Whether the counts agree with the list itself is checked in
# monitor.py before validation runs, because a schema can only ever
# check one field at a time.
PIPELINE_REPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "timestamp": {
            "type": "string",
            "format": "date-time"
        },
        "total_jobs": {
            "type": "integer",
            "minimum": 0
        },
        "successful_jobs": {
            "type": "integer",
            "minimum": 0
        },
        "failed_jobs": {
            "type": "integer",
            "minimum": 0
        },
        "running_jobs": {
            "type": "integer",
            "minimum": 0
        },
        "pending_jobs": {
            "type": "integer",
            "minimum": 0
        },
        "jobs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["success", "failed", "running", "pending"]
                    },
                    "timestamp": {
                        "type": "string",
                        "format": "date-time"
                    },
                    "duration": {
                        "type": "integer",
                        "minimum": 0
                    },
                    "pipeline_type": {
                        "type": "string",
                        "enum": ["build", "test", "deploy"]
                    }
                },
                "required": ["name", "status", "timestamp", "duration", "pipeline_type"]
            }
        }
    },
    "required": [
        "timestamp",
        "total_jobs",
        "successful_jobs",
        "failed_jobs",
        "running_jobs",
        "pending_jobs",
        "jobs"
    ]
}

_FORMAT_CHECKER = FormatChecker()


@_FORMAT_CHECKER.checks("date-time", raises=ValueError)
def _is_date_time(value):
    """Check one date-time string by actually parsing it.

    jsonschema ships no active date-time checker unless an rfc3339 parser
    happens to be installed, so the format check is registered here on top
    of datetime.fromisoformat, which parses everything this pipeline
    writes. A date with no time part is not a date-time and fails.
    """
    if not isinstance(value, str):
        return True
    if "T" not in value and "t" not in value:
        raise ValueError("date-time value has no time part")
    datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value)
    return True


def _validate_against_schema(report, schema):
    """Run one validation and report the outcome the same way for every caller."""
    try:
        validate(instance=report, schema=schema, format_checker=_FORMAT_CHECKER)
        return True
    except (ValidationError, SchemaError) as e:
        print(f"Schema validation error: {e.message}")
        return False


def validate_report(report):
    """
    Validate a pipeline report against PIPELINE_REPORT_SCHEMA.

    The report is checked against the built in schema, including the
    date-time format check registered above. Returns True if valid,
    False otherwise; a validation failure is printed, not raised.
    """
    return _validate_against_schema(report, PIPELINE_REPORT_SCHEMA)

def load_schema_from_file(schema_path):
    """
    Load a JSON schema from the file at schema_path.

    Returns the parsed schema, or None when the file cannot be read
    or parsed; the error is printed, not raised.
    """
    try:
        with open(schema_path, 'r') as f:
            schema = json.load(f)
        return schema
    except Exception as e:
        print(f"Error loading schema from file: {str(e)}")
        return None

def validate_report_with_file_schema(report, schema_path):
    """
    Validate a report against a schema loaded from a file.

    Returns False without validating when the schema file cannot be
    loaded, and otherwise returns the same True or False outcome as
    validate_report.
    """
    schema = load_schema_from_file(schema_path)
    if schema is None:
        return False

    return _validate_against_schema(report, schema)
