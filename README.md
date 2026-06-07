# 🕵️‍♂️ Facebook Ads Scraper

A robust, high-performance scraper designed to extract ads data from Facebook using Playwright and Facebook Graph API / GraphQL intercepts. It simulates human-like interactions to bypass detection systems and features automatic proxy rotation, FastAPI server integration, and dockerized deployment.

## ✨ Features

- **GraphQL & API Interception**: Directly captures ad data from Facebook network responses.
- **Human-like Interactions**: Simulates realistic typing, scroll rates, and cursor delays to evade anti-bot detection.
- **Proxy Rotation**: Integrates proxy rotators to secure continuous scrapings.
- **REST API Server**: Exposes scraping jobs, caching, and exporter endpoints using FastAPI.
- **Containerized**: Fully Dockerized with `docker-compose` support for easy deployment.

## 🛠️ Tech Stack

- **Core**: Python 3.10+
- **Web Automation**: Playwright (Async Python)
- **API Server**: FastAPI, Uvicorn
- **Containerization**: Docker, Docker Compose

## 🚀 Getting Started

### Prerequisites

- Docker and Docker Compose (recommended)
- OR Python 3.10+ and Playwright browsers

### Installation (Local)

1. Install requirements:
   ```bash
   pip install -r requirements.txt
   playwright install
   ```

2. Configure environment:
   Create a `src/config.py` configuration or set the corresponding environment variables (e.g., proxy credentials, Facebook credentials).

### Usage

#### Using Docker Compose (Recommended)

Build and run the FastAPI server and scraper:
```bash
docker-compose up --build
```

#### Running Locally

Start the API server:
```bash
python -m src.main
```
The server will run on `http://localhost:8000`. You can access the OpenAPI documentation at `/docs`.
