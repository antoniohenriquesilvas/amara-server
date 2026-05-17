import os
import json
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import uvicorn

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

LIVEAVATAR_API_KEY  = os.environ.get("LIVEAVATAR_API_KEY", "")
ELEVENLABS_API_KEY  = os.environ.get("ELEVENLABS_API_KEY", "")
ELEVENLABS_AGENT_ID = os.environ.get("ELEVENLABS_AGENT_ID", "")
LIVEAVATAR_AVATAR_ID = os.environ.get("LIVEAVATAR_AVATAR_ID", "")
OPENAI_API_KEY      = os.environ.get("OPENAI_API_KEY", "")

SANDBOX_AVATAR_ID = "dd73ea75-1218-4ef3-92ce-606d5f7fbc0a"  # Wayne — único avatar sandbox

@app.get("/")
def root():
    return {"status": "Amara server running", "version": "3.0"}

@app.get("/health")
def health():
    return {
        "ok": True,
        "liveavatar": bool(LIVEAVATAR_API_KEY),
        "elevenlabs": bool(ELEVENLABS_API_KEY),
        "agent": bool(ELEVENLABS_AGENT_ID),
        "openai": bool(OPENAI_API_KEY),
    }

@app.post("/setup-secret")
async def setup_secret():
    """Registra a chave ElevenLabs no LiveAvatar (roda uma vez só)"""
    if not LIVEAVATAR_API_KEY or not ELEVENLABS_API_KEY:
        raise HTTPException(400, "LIVEAVATAR_API_KEY ou ELEVENLABS_API_KEY nao configurados")

    async with httpx.AsyncClient(timeout=20) as client:
        # Verifica se já existe
        r = await client.get(
            "https://api.liveavatar.com/v1/secrets",
            headers={"x-api-key": LIVEAVATAR_API_KEY},
        )
        if r.status_code == 200:
            secrets = r.json().get("data", [])
            for s in secrets:
                if s.get("secret_type") == "ELEVENLABS_API_KEY":
                    return {"secret_id": s["id"], "already_existed": True}

        # Cria novo secret
        r = await client.post(
            "https://api.liveavatar.com/v1/secrets",
            headers={"x-api-key": LIVEAVATAR_API_KEY, "Content-Type": "application/json"},
            json={
                "secret_type": "ELEVENLABS_API_KEY",
                "secret_value": ELEVENLABS_API_KEY,
                "secret_name": "Amara ElevenLabs Key",
            },
        )
        if not r.is_success:
            raise HTTPException(r.status_code, f"Erro ao criar secret: {r.text}")

        data = r.json()
        secret_id = data.get("data", {}).get("id") or data.get("id")
        return {"secret_id": secret_id, "created": True}


@app.post("/start-session")
async def start_session(body: dict):
    """Inicia sessão LiveAvatar — sandbox ou produção"""
    if not LIVEAVATAR_API_KEY:
        raise HTTPException(400, "LIVEAVATAR_API_KEY nao configurado")

    is_sandbox  = body.get("sandbox", False)
    secret_id   = body.get("secret_id")
    agent_id    = body.get("agent_id", ELEVENLABS_AGENT_ID)
    avatar_id   = SANDBOX_AVATAR_ID if is_sandbox else (LIVEAVATAR_AVATAR_ID or None)

    async with httpx.AsyncClient(timeout=30) as client:

        if is_sandbox:
            # Sandbox: FULL mode com avatar Wayne, sem agente ElevenLabs
            payload = {
                "mode": "FULL",
                "is_sandbox": True,
                "avatar_id": SANDBOX_AVATAR_ID,
                "avatar_persona": {
                    "language": "pt",
                },
            }
        else:
            # Produção: LITE mode com ElevenLabs agent
            if not secret_id:
                raise HTTPException(400, "secret_id necessario para modo producao")
            if not agent_id:
                raise HTTPException(400, "ELEVENLABS_AGENT_ID nao configurado")

            payload = {
                "mode": "LITE",
                "elevenlabs_agent_config": {
                    "secret_id": secret_id,
                    "agent_id": agent_id,
                },
            }
            if avatar_id:
                payload["avatar_id"] = avatar_id

        r = await client.post(
            "https://api.liveavatar.com/v1/sessions/token",
            headers={"x-api-key": LIVEAVATAR_API_KEY, "Content-Type": "application/json"},
            json=payload,
        )

        if not r.is_success:
            raise HTTPException(r.status_code, f"LiveAvatar error: {r.text}")

        data  = r.json()
        token = (data.get("data", {}).get("token") or data.get("data", {}).get("session_token") or data.get("token") or data.get("session_token"))
        if not token:
            raise HTTPException(500, f"Sem token na resposta: {json.dumps(data)[:200]}")

        embed_url = f"https://app.liveavatar.com/embed?token={token}"
        return {"embed_url": embed_url, "token": token, "sandbox": is_sandbox}


@app.post("/analyze")
async def analyze(body: dict):
    """Analisa transcrição da sessão com OpenAI"""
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
