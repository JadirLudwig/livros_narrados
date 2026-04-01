import asyncio
import edge_tts
import os
import io
import pydub
import numpy as np
from pydub import AudioSegment
from pydub.effects import normalize
from pedalboard import Pedalboard, Compressor, HighpassFilter, Reverb, LowShelfFilter
from pedalboard.io import AudioFile

async def generate_chapter_audio(chapter_text: str, output_path: str, voice: str = "pt-BR-FranciscaNeural"):
    """
    Sintetiza áudio para um capítulo via edge-tts com retentativas em caso de erro.
    """
    max_retries = 3
    for attempt in range(max_retries):
        try:
            communicate = edge_tts.Communicate(chapter_text, voice)
            await communicate.save(output_path)
            return
        except Exception as e:
            if attempt == max_retries - 1:
                raise e
            wait = (attempt + 1) * 5
            print(f"Erro no TTS (tentativa {attempt+1}): {e}. Retentando em {wait}s...")
            await asyncio.sleep(wait)

def apply_voice_enhancement(input_path: str, output_path: str):
    """
    Aplica uma cadeia de efeitos profissionais (Pedalboard) para tornar
    a voz sintética mais natural e reduzir tons metálicos.
    """
    # 1. Carregar o áudio
    with AudioFile(input_path) as f:
        audio = f.read(f.frames)
        sample_rate = f.samplerate   # Corrigido de sample_rate para samplerate

    # 2. Definir Cadeia de Efeitos (Studio Voice Chain)
    board = Pedalboard([
        HighpassFilter(cutoff_frequency_hz=80),   # Remove graves de caixa/ruídos
        Compressor(threshold_db=-18, ratio=4),    # Dá corpo e estabilidade
        LowShelfFilter(cutoff_frequency_hz=400, gain_db=2), # Aquece a voz
        Reverb(room_size=0.05, dry_level=0.95, wet_level=0.03) # Ambiência sutil de estúdio
    ])

    # 3. Processar
    effected = board(audio, sample_rate)

    # 4. Salvar saída final em MP3 (128kbps é padrão para voz)
    with AudioFile(output_path, 'w', sample_rate, num_channels=effected.shape[0]) as f:
        f.write(effected)

def format_timestamp(ms: int) -> str:
    """Converte milissegundos para formato HH:MM:SS"""
    seconds = int((ms / 1000) % 60)
    minutes = int((ms / (1000 * 60)) % 60)
    hours = int((ms / (1000 * 60 * 60)) % 24)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

def merge_audio_files(chapters_info: list, output_path: str, lufs: float = -16.0, pause_duration_ms: int = 2500):
    """
    Une capítulos, aplica Pedalboard e retorna (caminho_arquivo, timestamps_formatados).
    chapters_info deve ser uma lista de dicionários com {"path": str, "title": str}
    """
    full_audio = AudioSegment.empty()
    silence = AudioSegment.silent(duration=pause_duration_ms)
    timestamps = []
    current_time_ms = 0
    
    for i, chap in enumerate(chapters_info):
        path = chap["path"]
        title = chap["title"]
        
        if os.path.exists(path):
            segment = AudioSegment.from_mp3(path)
            segment = segment.fade_in(500).fade_out(500)
            
            # Registrar timestamp para o YouTube
            short_title = title[:50] + "..." if len(title) > 50 else title
            timestamps.append(f"{format_timestamp(current_time_ms)} - {short_title}")
            
            full_audio += segment
            current_time_ms += len(segment)
            
            # Adicionar pausa (exceto no último)
            if i < len(chapters_info) - 1:
                full_audio += silence
                current_time_ms += pause_duration_ms
            
    full_audio = normalize(full_audio)
    
    # Processamento Premium Pedalboard
    temp_wav = output_path.replace(".mp3", "_raw.wav")
    full_audio.export(temp_wav, format="wav")
    
    try:
        apply_voice_enhancement(temp_wav, output_path)
    finally:
        if os.path.exists(temp_wav):
            os.remove(temp_wav)
            
    return output_path, timestamps
