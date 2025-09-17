import traceback
import logging
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Dict, Any, Optional
from dotenv import load_dotenv
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai.types import Content, Part
from fastapi.responses import StreamingResponse, JSONResponse
import asyncio
import json

# ---------------------------
# Import your agent hierarchy
# ---------------------------
# root_agent is defined in main.py as SequentialAgent([chd_agent])
from agent import root_agent
from subagent.agent import process_edi_text, knowledge_base

load_dotenv()

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger("chd_agent_api")

app = FastAPI(
    title="CHD Claim-Denial Agent API",
    description="FastAPI wrapper for CHD claim-denial engine with sub-agent architecture.",
    version="1.0.0",
)
session_service = InMemorySessionService()
runner = Runner(
    app_name="chd-denial-risk-engine",
    agent=root_agent,
    session_service=session_service
)

# ---------------------------
# Middleware
# ---------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------
# Request Models
# ---------------------------
class EDITextRequest(BaseModel):
    edi_text: str
    thread_id: str


class ClaimJSONRequest(BaseModel):
    claim: Dict[str, Any]
    session_id: str
    state: Optional[Dict[str, Any]] = None


# ---------------------------
# Endpoints
# ---------------------------
@app.get("/test")
def test():
    """Simple test endpoint to verify agent + KB load."""
    try:
        logger.debug("Test request received")
        return {
            "status": "ok",
            "agent_name": root_agent.name,
            "loaded_kb_sheets": list(knowledge_base.keys())
        }
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Test endpoint error: {e}\n{tb}")
        raise HTTPException(500, detail=f"Test error: {e}\nTraceback:\n{tb}")


@app.post("/analyze/edi-text")
async def analyze_edi_text(req: EDITextRequest):
    logger.debug("Received raw claim EDI for agent processing.")

    data = req.edi_text
    user_id = req.thread_id
    session_id = req.thread_id

    session = await session_service.get_session(
        app_name="chd-denial-risk-engine",
        user_id=user_id,
        session_id=session_id
    )
    if session is None:
        session = await session_service.create_session(
            app_name="chd-denial-risk-engine",
            user_id=user_id,
            session_id=session_id
        )

    # Prepare message
    new_message = Content(role="user", parts=[Part(text=data)])
    # new_message = Content(role="user", parts=[Part(text=decrypted_message)])

    async def event_generator():
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=new_message
        ):
            # yield f"data: {json.dumps(message)}\n\n"
            yield json.dumps(event.content.parts[0].text)
            await asyncio.sleep(0.01)  # Small delay to allow streaming

    return StreamingResponse(event_generator(), media_type="text/event-stream")
    # """Analyze raw EDI string input."""
    # try:
    #     logger.debug(f"Received EDI text length: {len(req.edi_text)}")
    #     logger.debug(f"EDI snippet: {req.edi_text[:200]!r}")

    # result = process_edi_text(req.edi_text)
    #     logger.debug(
    #         f"process_edi_text returned {len(result.get('claims', []))} claims")
    #     return result
    # except Exception as e:
    #     tb = traceback.format_exc()
    #     logger.error(f"Error in analyze_edi_text: {e}\n{tb}")
    #     raise HTTPException(
    #         500, detail=f"Processing error: {e}\nTraceback:\n{tb}")


@app.post("/analyze/edi-file")
async def analyze_edi_file(file: UploadFile = File(...)):
    """Analyze uploaded EDI file (.txt, .edi)."""
    try:
        logger.debug(f"Received file upload: {file.filename}")
        content = await file.read()
        edi_text = content.decode("utf-8", errors="ignore")
        # return process_edi_text(edi_text)
        data = edi_text
        user_id = "jnjskna"  # generate UUID
        session_id = "insisns"

        session = await session_service.get_session(
            app_name="chd-denial-risk-engine",
            user_id=user_id,
            session_id=session_id
        )
        if session is None:
            session = await session_service.create_session(
                app_name="chd-denial-risk-engine",
                user_id=user_id,
                session_id=session_id
            )

        # Prepare message
        new_message = Content(role="user", parts=[Part(text=data)])
        # new_message = Content(role="user", parts=[Part(text=decrypted_message)])

        async def event_generator():
            async for event in runner.run_async(
                user_id=user_id,
                session_id=session_id,
                new_message=new_message
            ):
                # yield f"data: {json.dumps(message)}\n\n"
                yield json.dumps(event.content.parts[0].text)
                await asyncio.sleep(0.01)  # Small delay to allow streaming

        return StreamingResponse(event_generator(), media_type="text/event-stream")
    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Error processing uploaded file: {e}\n{tb}")
        raise HTTPException(
            500, detail=f"File processing error: {e}\nTraceback:\n{tb}")
@app.post("/analyze/claim")
async def analyze_claim(req: ClaimJSONRequest):
    """Analyze parsed claim JSON using Runner; avoid sending DataFrames in payload."""
    try:
        logger.debug("Received raw claim JSON for agent processing.")

        user_id = req.session_id or "web_user"
        session_id = req.session_id or "web_session"

        # Ensure session exists
        session = await session_service.get_session(
            app_name="chd-denial-risk-engine",
            user_id=user_id,
            session_id=session_id
        )
        if session is None:
            await session_service.create_session(
                app_name="chd-denial-risk-engine",
                user_id=user_id,
                session_id=session_id
            )

        # Build JSON-safe payload
        edi_segments = req.claim.get("edi_meta", {}).get("segments", [])
        edi_data = "~".join(edi_segments) + "~" if isinstance(edi_segments, list) and len(edi_segments) > 0 else ""

        # Only include JSON-serializable fields; do NOT include knowledge_base or DataFrames
        payload = {
            "claim_id": req.claim.get("claim_id"),
            "edi_data": edi_data,
            "claim_data": req.claim,
            # If you want to pass minimal KB metadata without DataFrames:
            "kb_meta": {"loaded_sheets": list(knowledge_base.keys())}
        }

        # JSON-safe dump (fallback to str for any odd types)
        def json_safe(obj):
            try:
                import numpy as np
                import pandas as pd
                if obj is None or isinstance(obj, (str, int, float, bool)):
                    return obj
                if isinstance(obj, dict):
                    return {str(k): json_safe(v) for k, v in obj.items()}
                if isinstance(obj, (list, tuple, set)):
                    return [json_safe(x) for x in obj]
                if isinstance(obj, (np.generic,)):
                    return obj.item()
                if isinstance(obj, (pd.Series, pd.DataFrame, pd.Index)):
                    # Don't send KB/DataFrames; convert to a small summary or string
                    return str(obj.__class__.__name__)
                return str(obj)
            except Exception:
                return str(obj)

        new_message = Content(role="user", parts=[Part(text=json.dumps(json_safe(payload)))])

        # Run agent and capture last event text
        last_text: Optional[str] = None
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=new_message
        ):
            try:
                last_text = event.content.parts[0].text
            except Exception:
                continue

        if not last_text:
            raise RuntimeError("No content returned from agent.")

        # Parse JSON from agent text (supports ```json fences)
        def extract_json_from_text(text: str) -> Optional[Dict[str, Any]]:
            import re
            try:
                m = re.search(r"```(?:json)?\n([\s\S]*?)```", text, flags=re.IGNORECASE)
                json_text = m.group(1) if m else text
                return json.loads(json_text)
            except Exception:
                return None

        parsed = extract_json_from_text(last_text)
        if parsed is None:
            return JSONResponse(content={"answer": last_text})

        return JSONResponse(content=parsed)

    except Exception as e:
        tb = traceback.format_exc()
        logger.error(f"Agent execution error: {e}\n{tb}")
        raise HTTPException(500, detail=f"Agent execution error: {e}\nTraceback:\n{tb}")

# @app.post("/analyze/claim")
# def analyze_claim(req: ClaimJSONRequest):
#     """Directly analyze parsed claim JSON with root agent (SequentialAgent → chd_agent)."""
#     try:
#         logger.debug("Received raw claim JSON for agent processing.")
#         state = req.state if req.state else {"knowledge_base": knowledge_base}
#         result = root_agent.run(input=req.claim, state=state)

#         if hasattr(result, "items"):  # convert if it's dict-like
#             result = dict(result)

#         return result
#     except Exception as e:
#         tb = traceback.format_exc()
#         logger.error(f"Agent execution error: {e}\n{tb}")
#         raise HTTPException(
#             500, detail=f"Agent execution error: {e}\nTraceback:\n{tb}")
