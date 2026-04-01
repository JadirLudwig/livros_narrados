from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi import Request
from celery.result import AsyncResult
from worker.tasks import process_pdf_task
from fastapi.staticfiles import StaticFiles
import os
import uuid
import shutil
import json

# Necessário para usar OAuth em ambiente Localhost de HTTP simétrico
os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'

try:
    from google_auth_oauthlib.flow import Flow
except ImportError:
    pass  # Previne colapso no startup se o pacote estiver instalando em background

YOUTUBE_SCOPES = ['https://www.googleapis.com/auth/youtube.upload']
CLIENT_SECRETS_FILE = "/app/data/client_secret.json"
TOKEN_FILE = "/app/data/youtube_token.json"

# Variável de estado único do FastAPI para segurar a instância contendo o verificador PKCE
oauth_flow_session = {}



app = FastAPI(title="Livros Narrados Web")
templates = Jinja2Templates(directory="web/templates")

# Servir arquivos da pasta static
if not os.path.exists("web/static"):
    os.makedirs("web/static")
app.mount("/static", StaticFiles(directory="web/static"), name="static")

# Pastas de dados
UPLOAD_DIR = "/app/data/uploads"
OUTPUT_DIR = "/app/data/outputs"

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    return templates.TemplateResponse(request, "index.html")

def cleanup_old_data():
    """Remove todos os arquivos e pastas de uploads e outputs para manter apenas o último."""
    for folder in [UPLOAD_DIR, OUTPUT_DIR]:
        if not os.path.exists(folder):
            continue
        for filename in os.listdir(folder):
            file_path = os.path.join(folder, filename)
            try:
                if os.path.isfile(file_path) or os.path.islink(file_path):
                    os.unlink(file_path)
                elif os.path.is_dir(file_path):
                    shutil.rmtree(file_path)
            except Exception as e:
                print(f"Erro ao deletar {file_path}: {e}")

@app.post("/api/process_book")
async def process_book(
    file: UploadFile = File(...),
    gen_video: bool = Form(True),
    voice: str = Form("pt-BR-FranciscaNeural"),
    title: str = Form(""),
    author: str = Form(""),
    upload_youtube: bool = Form(False)
):
    # Limpar dados anteriores
    cleanup_old_data()

    # 1. Gerar ID único para o trabalho
    task_id = str(uuid.uuid4())
    book_dir = os.path.join(UPLOAD_DIR, task_id)
    os.makedirs(book_dir, exist_ok=True)
    
    # 2. Salvar o PDF
    pdf_path = os.path.join(book_dir, file.filename)
    with open(pdf_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    
    # 3. Disparar a Task no Celery
    options = {
        "gen_video": gen_video, 
        "filename": file.filename, 
        "voice": voice,
        "title": title,
        "author": author,
        "upload_youtube": upload_youtube
    }
    task = process_pdf_task.apply_async(args=[pdf_path, options], task_id=task_id)
    
    return {"task_id": task.id, "status": "PENDING"}

@app.get("/api/status/{task_id}")
async def get_status(task_id: str):
    task_result = AsyncResult(task_id)
    
    result = {
        "status": task_result.status,
        "message": ""
    }
    
    if task_result.status == 'PROGRESS':
        result["message"] = task_result.info.get('message', '')
    elif task_result.status == 'SUCCESS':
        result["message"] = "Tudo pronto!"
    elif task_result.status == 'FAILURE':
        result["message"] = str(task_result.info)
        
    return JSONResponse(result)

@app.get("/api/download_pack/{task_id}")
async def download_pack(task_id: str):
    # Por enquanto é um placeholder, simulando o download do PDF original
    # Na fase 4, isso entregará o ZIP real gerado pelo worker
    zip_path = os.path.join(OUTPUT_DIR, f"{task_id}_pack.zip")
    
    # Mock para teste: se o zip não existe, apenas diz que ainda não está pronto
    if not os.path.exists(zip_path):
        return JSONResponse({"error": "Arquivo ainda não gerado ou expirado."}, status_code=404)
        
    return FileResponse(zip_path, media_type='application/zip', filename=f"livro_narrado_{task_id}.zip")

@app.get("/api/youtube_status")
async def youtube_status():
    has_secret = os.path.exists(CLIENT_SECRETS_FILE)
    is_authenticated = os.path.exists(TOKEN_FILE)
    return JSONResponse({"has_secret": has_secret, "is_authenticated": is_authenticated})

@app.get("/auth/youtube")
async def auth_youtube(request: Request):
    """Gera o link da Google para login do usuário."""
    if not os.path.exists(CLIENT_SECRETS_FILE):
        return JSONResponse({"error": "Coloque o arquivo client_secret.json na pasta data primeiro."}, status_code=400)
    
    flow = Flow.from_client_secrets_file(
        CLIENT_SECRETS_FILE,
        scopes=YOUTUBE_SCOPES,
        redirect_uri=request.base_url._url.rstrip('/') + "/oauth2callback"
    )
    
    auth_url, _ = flow.authorization_url(prompt='consent')
    
    # Salvar a instância inter-requisições (PKCE / States)
    oauth_flow_session['flow'] = flow
    
    # O FastAPI redireciona você para a página oficial do Google.
    from fastapi.responses import RedirectResponse
    return RedirectResponse(auth_url)

@app.get("/oauth2callback")
async def oauth2callback(request: Request):
    """Recebe o token de autorização do Google e salva em JSON permanente."""
    flow = oauth_flow_session.get('flow')
    
    if not flow:
        return JSONResponse({"error": "Sessão de fluxo expirada. Recomece."}, status_code=400)
    
    # Ele automaticamente extrai o code e valida o State se passarmos a response_url em raw format
    flow.fetch_token(authorization_response=str(request.url))
    credentials = flow.credentials
    
    # Limpa a memória pra não entulhar o Uvicorn
    oauth_flow_session.clear()
    
    # Salvar para o Robot Celery poder usar!
    with open(TOKEN_FILE, 'w') as token_file:
        token_data = {
            'token': credentials.token,
            'refresh_token': credentials.refresh_token,
            'token_uri': credentials.token_uri,
            'client_id': credentials.client_id,
            'client_secret': credentials.client_secret,
            'scopes': credentials.scopes
        }
        json.dump(token_data, token_file)
        
    # Após o sucesso, envia o usuário de volta para o Dashboard inicial.
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/?youtube=success")

