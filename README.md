# Checkbox Analysis Service API

A FastAPI-based service for analyzing checkboxes from Hong Kong medical insurance claim forms using Google Document AI and Gemini AI models.

## Features

- **Asynchronous Task Processing**: Submit image analysis tasks and retrieve results via API
- **Document AI Integration**: Automatic checkbox region detection and cropping
- **Gemini AI Recognition**: Intelligent checkbox selection recognition
- **Redis Caching**: Stores task results in Redis for efficient retrieval
- **Google Cloud Storage Integration**: Optional GCS storage for analysis results
- **Comprehensive Logging**: Structured logging with loguru

## Prerequisites

- Python 3.10 or higher
- Docker and Docker Compose (for Docker deployment)
- Redis server (for caching task results)
- Google Cloud credentials (for Document AI, Gemini API and optional GCS)

## Configuration

Configure the service via environment variables in `.env`:

```bash
# Service Configuration
SERVICE_PORT=8000
SERVICE_HOST=0.0.0.0

# Redis Configuration
REDIS_HOST=redis              # Use 'redis' for Docker Compose, 'localhost' for local development
REDIS_PORT=6379
REDIS_PASSWORD=your_redis_password  # Optional
REDIS_POOL_SIZE=20
REDIS_TIMEOUT=120
REDIS_TTL_DAYS=60

# Document AI Configuration
DOCUMENTAI_PROJECT_ID=your-project-id
DOCUMENTAI_LOCATION=us
DOCUMENTAI_PROCESSOR_ID=your-processor-id
DOCUMENTAI_PROCESSOR_VERSION=your-processor-version

# Gemini Configuration
GOOGLE_CLOUD_PROJECT=your-project-id
GOOGLE_CLOUD_LOCATION=us-central1
GOOGLE_APPLICATION_CREDENTIALS=/path/to/your/service-account-key.json
GOOGLE_APPLICATION_CREDENTIALS_APP=/app/credentials/google-credentials.json  # Optional

# Google Cloud Storage (Optional)
GCS_BUCKET_NAME=your-bucket-name
GCS_PROJECT_ID=your-project-id
```

## API Endpoints

### Submit Checkbox Analysis Task

**POST** `/api/v1/checkbox/submit`

Submit an image for checkbox analysis.

**Request Parameters:**
- `image_file` (required): Image file (multipart/form-data)
- `extra` (optional): JSON string containing additional information to be stored with the task
- `gcs_folder_name` (optional): GCS folder name for storing results. Defaults to `"checkbox_analysis"` if not provided

**Response:**
```json
{
  "request_id": "uuid-string",
  "status": "PENDING",
  "created_at": "2024-01-01T00:00:00",
  "extra": null
}
```

### Get Checkbox Analysis Result

**POST** `/api/v1/checkbox/result/{request_id}`

Retrieve the result of a checkbox analysis task.

**Response (Completed):**
```json
{
  "request_id": "uuid-string",
  "status": "COMPLETED",
  "created_at": "2024-01-01T00:00:00",
  "updated_at": "2024-01-01T00:01:00",
  "checkbox_results": {
    "new_claim": true,
    "further_claim": false,
    "hospital_reimbursement": true,
    "hospital_cash": false,
    "weekly_indemnity": false,
    "medical_reimbursement": false,
    "consultant_or_broker": true,
    "policy_owner": false,
    "faster_payment_service": null,
    "cheque": null,
    "errors": []
  },
  "message": null,
  "extra": null
}
```

## Quick Start with Docker Compose

1. **Create a `.env` file** with your configuration (see above)

2. **Start services:**
   ```bash
   docker-compose up -d
   ```

3. **Check status:**
   ```bash
   docker-compose ps
   docker-compose logs -f
   ```

The service will be available at `http://localhost:8000`.

## Local Development Setup

1. **Clone and setup:**
   ```bash
   cd checkbox_ctf_copy_V3
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Configure environment:**
   - Create a `.env` file with your configuration
   - Set `GOOGLE_APPLICATION_CREDENTIALS` to your service account JSON path

3. **Run the service:**
   ```bash
   python main.py
   ```

## Project Structure

```
checkbox_ctf_copy_V3/
├── main.py                      # FastAPI application entry point
├── src/
│   ├── api.py                   # API routes and endpoints
│   ├── config.py                # Configuration management
│   ├── data_model.py            # Pydantic models and schemas
│   ├── gemini_service.py        # Google Gemini API client
│   ├── logging.py               # Logging configuration with loguru
│   ├── checkbox_pipeline.py     # Main checkbox analysis pipeline
│   ├── checkbox_prompts.py      # AI prompt templates for Gemini
│   ├── region_cropping.py       # Document AI region cropping
│   ├── schema_config.yaml       # Schema configuration
│   └── schema_bbox_extend.yaml  # Bounding box extension configuration
├── logs/                        # Application logs (auto-generated)
├── docker-compose.yml           # Docker Compose configuration
├── Dockerfile                   # Multi-stage Docker build file
├── requirements.txt             # Python dependencies
└── .env                         # Environment variables (create from template)
```

## Checkbox Fields

The service recognizes 10 checkbox fields:

1. `new_claim` / `further_claim` (mutually exclusive)
2. `hospital_reimbursement` / `hospital_cash` (multi-select, form type A)
3. `weekly_indemnity` / `medical_reimbursement` (multi-select, form type B)
4. `consultant_or_broker` / `policy_owner` (mutually exclusive)
5. `faster_payment_service` / `cheque` (mutually exclusive)

Each field returns a boolean value (`true` or `false`). However, `faster_payment_service` and `cheque` may return `null` if the fields are not detected by Document AI (i.e., their positions cannot be located on the form).

