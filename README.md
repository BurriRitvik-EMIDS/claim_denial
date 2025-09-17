# CHD Claim Denial Risk Engine
 
A FastAPI-based engine for analyzing healthcare claim denial risk, with a focus on Coronary Heart Disease (CHD) claims. The system combines rule-based validation, Bayesian scoring, and a structured knowledge base to assess denial likelihood across multiple CARC codes.
 
## Features
 
- **API endpoints** for analyzing raw EDI text, uploaded EDI files, and parsed claim JSON.
- **Bayesian + rules engine** for denial risk scoring and reason attribution.
- **Knowledge base** integration via Excel file (`CHD 1.xlsx`).
- **Sub-agent architecture** for modular claim analysis.
- **Streaming responses** for real-time feedback.
 
## Project Structure
 
```
CHD_DENIAL_AGENT-main/
├── agent.py                # Root agent definition (SequentialAgent)
├── main.py                 # FastAPI app and API endpoints
├── subagent/
│   ├── __init__.py
│   └── agent.py            # Core CHD claim-denial logic, KB loading, EDI parsing
├── CHD 1.xlsx              # Knowledge base (Excel)
├── .env                    # Environment variables (API keys, prompt URL)
├── .gitignore
└── __init__.py
```
 
## Setup
 
1. **Clone the repository** and ensure all files are present, especially `CHD 1.xlsx`.
2. **Install dependencies**:
    ```sh
    pip install fastapi uvicorn pydantic python-dotenv pandas requests google-adk
    ```
3. **Configure environment**:
    - Edit `.env` with your Google API key and prompt URL if needed.
    - Ensure the path to `CHD 1.xlsx` in `subagent/agent.py` is correct for your system.
 
4. **Run the API server**:
    ```sh
    uvicorn main:app --reload
    ```
 
## API Endpoints
 
- `GET /test`  
  Health check. Returns agent name and loaded KB sheets.
 
- `POST /analyze/edi-text`  
  Analyze raw EDI text.  
  **Body:**  
  ```json
  {
    "edi_text": "EDI string here",
    "thread_id": "unique-session-id"
  }
  ```
 
- `POST /analyze/edi-file`  
  Analyze uploaded EDI file (`.txt`, `.edi`).  
  **Form field:** `file`
 
- `POST /analyze/claim`  
  Analyze parsed claim JSON.  
  **Body:**  
  ```json
  {
    "claim": { ... },
    "session_id": "unique-session-id"
  }
  ```
 
## Knowledge Base
 
- The knowledge base is loaded from `CHD 1.xlsx` and used for ICD10, CPT, and other code lookups.
- Sheets like `ICD10` are used to determine CHD relevance and support Bayesian scoring.
 
## Customization
 
- **Prompts:**  
  The agent's instruction prompt is fetched from the URL in `.env` (`CHD_PROMPT_GITHUB`).
- **Agent logic:**  
  Modify `subagent/agent.py` for custom scoring, evidence handling, or KB integration.
