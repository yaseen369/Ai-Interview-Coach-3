# AI Interview Coach (AI Hiring Tool)

A full-stack recruitment support system that helps organizations screen
candidates faster by combining: - **ATS-style resume evaluation** (match
score, strengths/weaknesses, keywords) - **Real-time interview session**
(WebSocket Q/A + feedback + summary) - **HR/Admin view** for ranking
candidates and exporting a **DOCX** evaluation report

> Note: This repository contains the **source code only**. Reports and
> documents are intentionally excluded.

------------------------------------------------------------------------

## Key Features

### Candidate

-   Select a job/role and view requirements
-   Upload resume (**PDF / DOCX / TXT**) and receive ATS-style
    evaluation
-   Start an interview session and answer questions (text + optional
    voice)
-   Receive feedback and a final interview summary

### HR/Admin

-   Create/manage job posts (title, description, time limits, question
    count, scoring weights)
-   View candidates and **rank** them using weighted scoring
-   Download a professional **DOCX** report that includes:
    -   Score summary (resume, interview, weights, final score)
    -   Job requirements
    -   Extracted resume text
    -   ATS evaluation details
    -   Interview Q/A + feedback + overall summary

------------------------------------------------------------------------

## Tech Stack

-   **Frontend:** React
-   **Backend:** FastAPI (Python)
-   **Real-time:** WebSocket (interview session)
-   **Database:** PostgreSQL (SQLAlchemy)
-   **AI Integration:** HuggingFace Router (OpenAI-compatible chat
    completion)
-   **Resume Parsing:** PyPDF2 (+ DOCX/TXT support)
-   **Report Export:** python-docx
-   **Optional Voice:** SpeechRecognition + pydub

------------------------------------------------------------------------

## Project Structure (Typical)

    .
    ├── backend/
    │   ├── main.py
    │   ├── requirements.txt
    │   ├── .env
    │   └── ...
    └── frontend/
        ├── package.json
        ├── src/
        │   ├── App.js
        │   ├── App.css
        │   └── ...
        └── ...

------------------------------------------------------------------------

## Requirements

### System Requirements

-   **Windows 10/11**
-   **Python 3.10+** (recommended: 3.11)
-   **Node.js 18+**
-   **PostgreSQL 14+**

------------------------------------------------------------------------

## Environment Variables

Create a `.env` file inside `backend/`:

    HF_API_KEY=your_huggingface_token
    HF_MODEL_NAME=meta-llama/Meta-Llama-3-8B-Instruct
    DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/ai_interview_db
    HR_USERNAME=admin
    HR_PASSWORD=12345

------------------------------------------------------------------------

## How to Run (Windows)

### 1) Clone Repository

    git clone https://github.com/yaseen369/Ai-Interview-Coach-3.git
    cd Ai-Interview-Coach-3

------------------------------------------------------------------------

### 2) Backend Setup

    cd backend
    python -m venv venv
    venv\Scripts\activate
    pip install -r requirements.txt

------------------------------------------------------------------------

### 3) Create Database

Create database in PostgreSQL:

    CREATE DATABASE ai_interview_db;

------------------------------------------------------------------------

### 4) Run Backend

    uvicorn main:app --reload

Backend runs at:

    http://127.0.0.1:8000

------------------------------------------------------------------------

### 5) Frontend Setup

Open new terminal:

    cd frontend
    npm install
    npm start

Frontend runs at:

    http://localhost:3000

------------------------------------------------------------------------

## How to Use

### Candidate

1.  Select job
2.  Upload resume
3.  Start interview
4.  Answer questions
5.  View feedback

### HR/Admin

1.  Login
2.  Create jobs
3.  View candidates
4.  Download reports

------------------------------------------------------------------------

## Generated Files

-   Reports download to browser Downloads folder
-   Uploaded resumes stored in backend folder or database

------------------------------------------------------------------------

## Common Issues

### Failed to fetch

-   Ensure backend is running on port 8000
-   Check firewall / VPN

### DOCX errors

    pip install python-docx

### PostgreSQL errors

-   Confirm DB exists
-   Verify DATABASE_URL

------------------------------------------------------------------------

## Security Notes

-   Do not commit `.env`
-   Do not store real personal data publicly

------------------------------------------------------------------------

## Roadmap

-   Voice interviews
-   Multi-model scoring
-   Analytics dashboard
-   Fraud detection

------------------------------------------------------------------------

## License

Academic use only.
