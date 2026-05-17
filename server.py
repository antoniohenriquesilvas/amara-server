import os
import json
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ANAM_API_KEY   = os.environ.get("ANAM_API_KEY", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")

@app.get("/")
def root():
    return {"status": "Amara server running", "version": "4.0"}

@app.get("/health")
def health():
    return {
        "ok": True,
        "anam": bool(ANAM_API_KEY),
        "openai": bool(OPENAI_API_KEY),
    }

@app.post("/start-session")
async def start_session(body: dict):
    if not ANAM_API_KEY:
        raise HTTPException(400, "ANAM_API_KEY nao configurado")

    system_prompt = body.get("system_prompt",
        "Voce e Amara, uma terapeuta especializada em desenvolvimento pessoal e amadurecimento emocional. "
        "Fale sempre em portugues brasileiro. Seja acolhedora, empatica e profissional. "
        "Faca perguntas reflexivas e profundas. Valide os sentimentos antes de oferecer perspectivas."
    )

    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            "https://api.anam.ai/v1/auth/session-token",
            headers={
                "Authorization": f"Bearer {ANAM_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "personaConfig": {
                    "name": "Amara",
                    "systemPrompt": system_prompt,
                    "maxSessionLengthSeconds": 2400,
                }
            },
        )

        if not r.is_success:
            raise HTTPException(r.status_code, f"Anam error: {r.text}")

        data = r.json()
        session_token = data.get("sessionToken") or data.get("session_token")
        if not session_token:
            raise HTTPException(500, f"Sem token na resposta: {json.dumps(data)[:200]}")

        return {"session_token": session_token}


@app.post("/analyze")
async def analyze(body: dict):
    if not OPENAI_API_KEY:
        return {"summary": "Sessao realizada.", "themes": [], "insights": [],
                "concerns": [], "progress": "neutro", "progressNote": "Sessao concluida"}

    conv = body.get("conversation", "")
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"},
            json={
                "model": "gpt-4o-mini",
                "max_tokens": 600,
                "messages": [{"role": "user", "content":
                    f'Analise esta sessao terapeutica. Retorne SOMENTE JSON valido sem markdown:\n'
                    f'{{"summary":"resumo em 3-4 frases","themes":["temas"],"insights":["insights"],'
                    f'"concerns":["pontos de atencao"],"progress":"positivo|neutro|negativo","progressNote":"frase curta"}}\n\n'
                    f'SESSAO:\n{conv}'
                }],
            },
        )
        if not r.is_success:
            return {"summary": conv[:200], "themes": [], "insights": [],
                    "concerns": [], "progress": "neutro", "progressNote": ""}
        raw = r.json()["choices"][0]["message"]["content"] or ""
        raw = raw.replace("```json", "").replace("```", "").strip()
        try:
            return json.loads(raw)
        except Exception:
            return {"summary": raw[:200], "themes": [], "insights": [],
                    "concerns": [], "progress": "neutro", "progressNote": ""}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("server:app", host="0.0.0.0", port=port)
