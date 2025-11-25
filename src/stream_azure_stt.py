import argparse
import os
import queue
import sys
from pathlib import Path
from typing import Iterable, Optional, Dict, Any
import locale
import unicodedata
import time
import threading
from datetime import datetime
import re

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - zoneinfo is available on 3.9+
    ZoneInfo = None  # type: ignore

import pyaudio
import azure.cognitiveservices.speech as speechsdk

from openai import AzureOpenAI, OpenAI
from rag import load_faiss_index_and_metadata, query_faiss_index

# Load environment variables EARLY - before TTS handler selection
def load_env_file_early():
    env_file = Path(__file__).parent.parent / '.env'
    if env_file.exists():
        with open(env_file, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    os.environ[key.strip()] = value.strip()

load_env_file_early()

# TTS Handler Selection based on TTS_ENGINE environment variable
# Default to 'gemini' so Gemini TTS is used unless overridden by env var
tts_engine = os.getenv('TTS_ENGINE', 'gemini').lower()
TTSHandler = None

if tts_engine == 'gemini':
    try:
        # Try optimized handler first
        from optimized_gemini_tts import OptimizedGeminiTTSHandler as TTSHandler
        print("⚡ Using OPTIMIZED Gemini TTS Handler (RAM-cached, ultra-fast)")
    except ImportError as e1:
        try:
            # Fallback to standard Gemini handler
            from gemini_tts_handler import GeminiTTSHandler as TTSHandler
            print("🎤 Using Gemini TTS Handler (standard)")
        except ImportError as e2:
            print(f"❌ Failed to import Gemini TTS: {e2}")
            print("⚠️ Falling back to other TTS handlers")

if TTSHandler is None:
    try:
        from ultra_fast_tts import UltraFastTTSHandler as TTSHandler
        print("⚡ Using Ultra-Fast TTS Handler")
    except ImportError:
        try:
            from fast_tts_handler import FastTTSHandler as TTSHandler
            print("🚀 Using Fast TTS Handler")
        except ImportError:
            from tts_handler import TTSHandler
            print("📢 Using Standard TTS Handler")

WELCOME_PROMPT = "ආයුබෝවන්, සම්පත් බැංකුවට ඔබව සාදරයෙන්  පිළිගන්නෙමු. මම ඔබට සහය දැක්වීමට සිටින, සම්පත් බැංකුවේම කෘතිම බුද්ධි නියෝජිතයාය....මම අද කෙසේද ඔබට  සහාය වන්නේ?"
FAREWELL_DISPLAY = "🛑 පරිශීලකයා විසින් නතර කරන ලදී\n👋 සම්පත් බැංකුව හා එක් වූවාට ඔබට ස්තූතියි සුභ දවසක්!"
FAREWELL_TTS = "සම්පත් බැංකුව හා එක් වූවාට ඔබට ස්තූතියි..... සුභ දවසක්!!"

TTS_SAMPLE_RATE = 16000
TTS_CHANNELS = 1
TTS_SAMPLE_WIDTH = 2  # bytes per sample for 16-bit PCM
TTS_CHUNK_DURATION = 0.1  # seconds
TTS_CHUNK_BYTES = int(TTS_SAMPLE_RATE * TTS_CHANNELS * TTS_SAMPLE_WIDTH * TTS_CHUNK_DURATION)

stop_tts_event = threading.Event()

# Set UTF-8 encoding for proper Sinhala character display
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# Number to Sinhala word conversion system
SINHALA_NUMBERS = {
    0: "බිංදුව", 1: "එක", 2: "දෙක", 3: "තුන", 4: "හතර", 5: "පහ",
    6: "හය", 7: "හත", 8: "අට", 9: "නවය", 10: "දහය"
}

SINHALA_TENS = {
    20: "විස්ස", 30: "තිස්", 40: "හතළිස්", 50: "පනහ",
    60: "හැට", 70: "හැත්තෑව", 80: "අසූව", 90: "අනූව"
}

SINHALA_HUNDREDS = {
    100: "සිය", 200: "දෙසිය", 300: "තුන්සිය", 400: "හතර්සිය", 
    500: "පන්සිය", 600: "හය්සිය", 700: "හත්සිය", 800: "අට්සිය", 900: "නව්සිය"
}

def number_to_sinhala_words(num):
    """Convert a number to Sinhala words"""
    if not isinstance(num, (int, float)) and not str(num).replace('.', '').replace('-', '').isdigit():
        return str(num)
    
    num = int(float(num)) if isinstance(num, (str, float)) else num
    
    if num == 0:
        return "බිංදුව"
    
    if num < 0:
        return "අණ " + number_to_sinhala_words(-num)
    
    if num < 11:
        return SINHALA_NUMBERS[num]
    
    if num < 20:
        if num == 11: return "එකොළහ"
        elif num == 12: return "දොළහ"
        elif num == 13: return "තෙරහ"
        elif num == 14: return "චතුර්දශ"
        elif num == 15: return "පනරහ"
        elif num == 16: return "සොළහ"
        elif num == 17: return "දසහත"
        elif num == 18: return "දසඅට"
        elif num == 19: return "දසනව"
    
    if num < 100:
        tens, ones = divmod(num, 10)
        if tens * 10 in SINHALA_TENS:
            result = SINHALA_TENS[tens * 10]
            if ones > 0:
                result += " " + SINHALA_NUMBERS[ones]
            return result
    
    if num < 1000:
        hundreds, remainder = divmod(num, 100)
        if hundreds * 100 in SINHALA_HUNDREDS:
            result = SINHALA_HUNDREDS[hundreds * 100]
        else:
            result = SINHALA_NUMBERS[hundreds] + "සිය"
        
        if remainder > 0:
            result += " " + number_to_sinhala_words(remainder)
        return result
    
    if num < 100000:
        thousands, remainder = divmod(num, 1000)
        if thousands == 1:
            result = "දහස"
        elif thousands == 2:
            result = "දෙදහස"
        else:
            result = number_to_sinhala_words(thousands) + " දහස"
        
        if remainder > 0:
            result += " " + number_to_sinhala_words(remainder)
        return result
    
    if num < 10000000:
        lakhs, remainder = divmod(num, 100000)
        if lakhs == 1:
            result = "ලක්ෂය"
        else:
            result = number_to_sinhala_words(lakhs) + " ලක්ෂ"
        
        if remainder > 0:
            result += " " + number_to_sinhala_words(remainder)
        return result
    
    if num < 1000000000:
        crores, remainder = divmod(num, 10000000)
        if crores == 1:
            result = "කෝටිය"
        else:
            result = number_to_sinhala_words(crores) + " කෝටි"
        
        if remainder > 0:
            result += " " + number_to_sinhala_words(remainder)
        return result
    
    # For very large numbers
    return str(num)

def convert_numbers_to_sinhala_in_text(text):
    """Convert all numbers in text to Sinhala words"""
    if not text:
        return text
    
    # Pattern to match numbers (including decimals, percentages, years, etc.)
    number_pattern = r'\b\d+(?:\.\d+)?%?\b'
    
    def replace_number(match):
        number_str = match.group()
        
        # Handle percentages
        if number_str.endswith('%'):
            num = number_str[:-1]
            return number_to_sinhala_words(num) + " ප්‍රතිශතය"
        
        # Handle regular numbers
        return number_to_sinhala_words(number_str)
    
    # Replace all numbers with Sinhala words
    result = re.sub(number_pattern, replace_number, text)
    
    # Handle specific banking terms with numbers
    result = re.sub(r'\bEMI\b', 'මාසික වාරිකය', result, flags=re.IGNORECASE)
    result = re.sub(r'\bATM\b', 'ස්වයංක්‍රීය ටන් යන්ත්‍රය', result, flags=re.IGNORECASE)
    result = re.sub(r'\bPIN\b', 'රහස් අංකය', result, flags=re.IGNORECASE)
    
    return result

# Set locale for proper Unicode handling
try:
    # Try Sinhala locale first
    locale.setlocale(locale.LC_ALL, 'si_LK.UTF-8')
    os.environ['LANG'] = 'si_LK.UTF-8'
    os.environ['LC_ALL'] = 'si_LK.UTF-8'
except:
    try:
        # Fallback to English UTF-8
        locale.setlocale(locale.LC_ALL, 'en_US.UTF-8')
        os.environ['LANG'] = 'en_US.UTF-8'
        os.environ['LC_ALL'] = 'en_US.UTF-8'
    except:
        try:
            # Final fallback
            locale.setlocale(locale.LC_ALL, 'C.UTF-8')
        except:
            pass  # Use system default

# Load environment variables from .env file if it exists
def load_env_file():
    env_file = Path(__file__).parent.parent / '.env'
    if env_file.exists():
        with open(env_file, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    os.environ[key.strip()] = value.strip()

load_env_file()

# Initialize OpenAI client (Official OpenAI API)
openai_client = None
model_name = None
enable_ai_responses = False
enable_rag = os.getenv('ENABLE_RAG', 'false').lower() == 'true'
rag_index = None
rag_metadata = []
_rag_initialized = False
_rag_lock = threading.Lock()
_last_interim_display = ""
conversation_context = "Sampath Bank in Sri Lanka"
BASE_SYSTEM_PROMPT = (
  "You are a courteous Sampath Bank virtual agent. Respond in Sinhala and sinhala use simple language and friendly customer receptionist always use english and singlish day today words , keep answers"
    " concise, stay focused on banking support, and prioritise information from any provided"
    " knowledge base snippets. If the knowledge base does not cover a question, acknowledge"
    " that limitation before offering general guidance. "
    "IMPORTANT: Always write ALL numbers using Sinhala words only. Never use digits (0-9). "
    "Examples: Write 2018 as 'දෙදහස් දහ අට', 25% as 'විස්ස පහ ප්‍රතිශතය', "
    "100 as 'සිය', 1000 as 'දහස'. Convert ALL numerical values to proper Sinhala words."
)


def _get_colombo_now() -> tuple[datetime, str, bool]:
    """Return current timestamp, timezone label, and Sunday flag."""
    tz_name = os.getenv("BANK_TIMEZONE", "Asia/Colombo")
    tz_label = tz_name
    tz_obj = None

    if ZoneInfo is not None:
        try:
            tz_obj = ZoneInfo(tz_name)
        except Exception:
            tz_label = "local system time"
    else:
        tz_label = "local system time"

    now = datetime.now(tz_obj) if tz_obj else datetime.now()
    is_sunday = now.weekday() == 6
    return now, tz_label, is_sunday


def build_system_prompt() -> str:
    """Compose the dynamic system prompt with temporal context."""
    now, tz_label, is_sunday = _get_colombo_now()
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M")
    day_name = now.strftime("%A")

    sunday_guidance = (
        "Always remind callers that physical branches are closed on Sundays,"
        " and offer digital or ATM alternatives first."
    ) if is_sunday else (
        "If asked about branch hours, provide the standard schedule and suggest"
        " confirming availability for specific services."
    )

    temporal_context = (
        f"Today is {day_name} {date_str}, current time {time_str} ({tz_label}). "
        f"{sunday_guidance}"
    )

    return f"{BASE_SYSTEM_PROMPT} {temporal_context}"

try:
    # Use official OpenAI API (much more reliable!)
    if os.getenv('OPENAI_API_KEY'):
        openai_client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        model_name = os.getenv('OPENAI_MODEL', 'gpt-3.5-turbo')
        print(f"🤖 OpenAI API සම්බන්ධ කරමින්: {model_name}")
        
        # Test the connection
        test_response = openai_client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": "හෙලෝ"}],
            max_tokens=10
        )
        
        enable_ai_responses = os.getenv('ENABLE_AI_RESPONSES', 'false').lower() == 'true'
        print(f"✅ OpenAI සම්බන්ධතාවය සාර්ථකයි!")
        print(f"🌟 AI සිංහල පිළිතුරු සක්‍රිය: {enable_ai_responses}")
        
    else:
        print("⚠️ OPENAI_API_KEY .env ගොනුවේ නැත")
        enable_ai_responses = False
        
except Exception as e:
    print(f"❌ OpenAI දෝෂයක්: {str(e)}")
    print("🔄 AI responses අක්‍රිය කරමින්...")
    enable_ai_responses = False

def normalize_sinhala_text(text):
    """Normalize Sinhala text to fix common character encoding issues"""
    if not text:
        return text
    
    # Normalize Unicode characters (NFC is standard for Sinhala)
    normalized = unicodedata.normalize('NFC', text)
    
    # Remove problematic zero-width characters that can cause display issues
    normalized = normalized.replace('\u200c', '')  # Remove ZWNJ
    normalized = normalized.replace('\u200d', '')  # Remove ZWJ
    normalized = normalized.replace('\ufeff', '')  # Remove BOM
    
    # Ensure proper Sinhala character combinations
    # Fix common spacing issues
    normalized = ' '.join(normalized.split())  # Normalize whitespace
    
    return normalized


def ensure_rag_resources() -> bool:
    """Lazy-load the FAISS index and metadata when RAG is enabled."""
    global rag_index, rag_metadata, _rag_initialized

    if not enable_rag:
        return False

    if _rag_initialized:
        return rag_index is not None and bool(rag_metadata)

    with _rag_lock:
        if _rag_initialized:
            return rag_index is not None and bool(rag_metadata)

        embeddings_dir = Path(__file__).parent.parent / 'embeddings'
        index_path = embeddings_dir / 'faiss_index.bin'
        metadata_path = embeddings_dir / 'faiss_sources.json'

        if not index_path.exists() or not metadata_path.exists():
            print("ℹ️ RAG index not found. Run `python3 src/index_knowledge_base.py` to build it.")
            _rag_initialized = True
            return False

        try:
            loaded_index, loaded_metadata = load_faiss_index_and_metadata(index_path, metadata_path)
            if loaded_index is None or not loaded_metadata:
                print("❌ RAG දත්ත ලෝඩ් කිරීමට නොහැකි විය.")
                rag_index = None
                rag_metadata = []
            else:
                rag_index = loaded_index
                rag_metadata = loaded_metadata
                print(f"📚 Knowledge base සම්බන්ධයි: {len(rag_metadata)} ප්‍රමාණයක්")
        except Exception as load_err:
            print(f"❌ RAG දෝෂයක්: {load_err}")
            rag_index = None
            rag_metadata = []
        finally:
            _rag_initialized = True

    return rag_index is not None and bool(rag_metadata)


def get_sinhala_response(prompt: str) -> str:
    global conversation_context

    # Wrap the user prompt with the context
    if conversation_context:
        user_prompt = f"Context: {conversation_context}\n\nUser: {prompt}"
    else:
        user_prompt = prompt

    if not openai_client:
        return ""

    # RAG Integration: Query knowledge base for relevant information
    rag_context_blocks = []
    if enable_rag and ensure_rag_resources():
        try:
            top_k = max(1, int(os.getenv('RAG_TOP_K', '3')))
            results = query_faiss_index(
                rag_index,
                rag_metadata,
                prompt,
                client=openai_client,
                top_k=top_k,
            )
            for item in results:
                content = (item.get('content') or '').strip()
                if not content:
                    continue
                snippet = content if len(content) <= 800 else content[:800].rsplit(' ', 1)[0]
                source_name = Path(item.get('source', 'Knowledge base')).name
                rag_context_blocks.append(f"මූලාශ්‍රය: {source_name}\n{snippet}")
        except Exception as rag_error:
            print(f"⚠️ RAG දෝෂයක්: {rag_error}")

    # Append RAG context to the user prompt if available
    if rag_context_blocks:
        kb_context = "\n\n".join(rag_context_blocks)
        user_prompt = f"{user_prompt}\n\nKnowledge Base:\n{kb_context}"
        print(f"📚 RAG සක්‍රිය: {len(rag_context_blocks)} දැනුම් අංශ භාවිතා කෙරේ")

    # Call the AI model
    system_message = build_system_prompt()
    
    print(f"🔧 System prompt length: {len(system_message)}")  # Debug: system prompt length
    print(f"🤖 AI Request: {user_prompt[:100]}...")  # Debug: show request
    
    try:
        print(f"🔗 Making API call with model: {model_name}")  # Debug: API call details
        response = openai_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": user_prompt}
            ],
            max_tokens=200,
            temperature=0.7
        )
        print("✅ AI API call successful")  # Debug: API success
        print(f"🔍 Response type: {type(response)}")  # Debug: response type
    except Exception as api_error:
        global enable_ai_responses
        print(f"❌ AI API දෝෂයක්: {api_error}")
        print(f"❌ Error type: {type(api_error)}")  # Debug: error type
        print("🔄 AI responses අක්‍රිය කරමින්...")
        enable_ai_responses = False
        return ""

    content = ""
    try:
        # Newer OpenAI SDK returns structured objects; support both dict & object access
        first_choice = response.choices[0] if hasattr(response, "choices") else response["choices"][0]
        message = getattr(first_choice, "message", None)
        if isinstance(message, dict):
            content = message.get("content", "")
        elif message is not None:
            content = getattr(message, "content", "") or ""
        else:
            # Fallback for dict-like response
            content = first_choice.get("message", {}).get("content", "")
    except Exception as parse_error:
        print(f"❌ AI පිළිතුරු කියවීමේ දෝෂයක්: {parse_error}")
        return ""

    print(f"🤖 AI Raw Response: '{content}'")  # Debug: show raw response
    
    try:
        # Convert all numbers to Sinhala words before returning
        print("🔄 Converting numbers to Sinhala...")  # Debug: number conversion start
        content_with_sinhala_numbers = convert_numbers_to_sinhala_in_text(content)
        print(f"🔄 After number conversion: '{content_with_sinhala_numbers}'")  # Debug: after conversion
        
        print("🔄 Normalizing text...")  # Debug: normalization start
        final_response = normalize_sinhala_text(content_with_sinhala_numbers)
        print(f"🤖 AI Final Response: '{final_response}'")  # Debug: show final response
        
        return final_response
    except Exception as post_process_error:
        print(f"❌ Post-processing error: {post_process_error}")
        # Return the raw content if post-processing fails
        return content

def get_display_width(text):
    """Calculate display width accounting for Sinhala characters"""
    width = 0
    for char in text:
        if ord(char) >= 0x0D80 and ord(char) <= 0x0DFF:  # Sinhala Unicode range
            width += 2  # Sinhala characters often take more space
        else:
            width += 1
    return width


def _clear_interim_line():
    """Clear the previously printed interim line from stdout"""
    global _last_interim_display
    if not _last_interim_display:
        return
    sys.stdout.write("\r" + " " * get_display_width(_last_interim_display) + "\r")
    sys.stdout.flush()
    _last_interim_display = ""


def on_recognizing(evt: speechsdk.SpeechRecognitionEventArgs, show_lang: bool = True) -> None:
    """Handle interim recognition events"""
    global _last_interim_display
    text = normalize_sinhala_text(evt.result.text)
    if text:
        stop_tts_event.set()  # Stop any current TTS playback
        
        # Interrupt TTS immediately when user starts speaking
        if tts_handler and hasattr(tts_handler, 'interrupt_speech'):
            tts_handler.interrupt_speech()
        
        # Clear the context to forget previous words
        _last_interim_display = ""

def on_recognized(evt: speechsdk.SpeechRecognitionEventArgs, show_lang: bool = True) -> None:
    """Handle final recognition events and trigger AI/TTS"""
    # Note: Don't interrupt TTS here - that's handled in on_recognizing when user speaks
    # This function generates the AI response which will play via TTS

    if evt.result.reason != speechsdk.ResultReason.RecognizedSpeech:
        if evt.result.reason == speechsdk.ResultReason.NoMatch:
            _clear_interim_line()
            print("🤷‍♀️ වාක්‍යය හඳුනාගත නොහැකිවුණි.")
        return

    text = normalize_sinhala_text(evt.result.text)
    if not text:
        return

    _clear_interim_line()

    prefix = ""
    if show_lang and getattr(evt.result, "language", None):
        prefix = f"[{evt.result.language}] "

    print(f"✅ {prefix}{text}")

    if enable_ai_responses:
        print(f"🔄 Requesting AI response for: '{text}'")  # Debug: request start
        ai_reply = get_sinhala_response(text)
        print(f"🔍 AI response received: '{ai_reply}' (length: {len(ai_reply)})")  # Debug: response received
        if ai_reply:
            print(f"🤖 {ai_reply}")
            speak_sinhala_text(ai_reply)
        else:
            print("⚠️ AI response is empty!")  # Debug: empty response

    global conversation_context
    # Removed redundant normalization

    if conversation_context is None:
        conversation_context = text  # Set the initial context
        print(f"🌍 Context set to: {conversation_context}")
    else:
        update_context_if_needed(text)  # Update context if needed


def on_canceled(evt: speechsdk.SpeechRecognitionCanceledEventArgs) -> None:
    """Handle cancellation events from the recognizer"""
    _clear_interim_line()
    print("❌ Azure Speech සේවය නතර විය.")
    if evt.reason:
        print(f"   ↳ හේතුව: {evt.reason}")
    result = getattr(evt, "result", None)
    details = getattr(result, "cancellation_details", None)
    if details:
        if getattr(details, "error_code", None):
            print(f"   ↳ දෝෂ කේතය: {details.error_code}")
        if getattr(details, "error_details", None):
            print(f"   ↳ විස්තර: {details.error_details}")


def list_devices(pa: pyaudio.PyAudio) -> None:
    for i in range(pa.get_device_count()):
        info = pa.get_device_info_by_index(i)
        if int(info.get("maxInputChannels", 0)) > 0:
            print(f"[{i}] {info['name']} - {int(info['maxInputChannels'])} ch @ {int(info.get('defaultSampleRate', 0))} Hz")


class MicrophoneStream:
    def __init__(self, rate: int, chunk: int, device_index: Optional[int] = None, channels: int = 1):
        self.rate = rate
        self.chunk = chunk
        self.channels = channels
        self.device_index = device_index
        self._audio_interface = pyaudio.PyAudio()
        self._buff: "queue.Queue[bytes]" = queue.Queue()
        self._closed = True

    def __enter__(self):
        kwargs = dict(
            format=pyaudio.paInt16,
            channels=self.channels,
            rate=self.rate,
            input=True,
            frames_per_buffer=self.chunk,
            stream_callback=self._fill_buffer,
        )
        if self.device_index is not None:
            kwargs["input_device_index"] = self.device_index
        self._stream = self._audio_interface.open(**kwargs)
        self._closed = False
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            self._stream.stop_stream()
            self._stream.close()
        finally:
            self._closed = True
            self._buff.put(None)
            self._audio_interface.terminate()

    def _fill_buffer(self, in_data, frame_count, time_info, status_flags):
        self._buff.put(in_data)
        return None, pyaudio.paContinue

    def generator(self) -> Iterable[bytes]:
        while not self._closed:
            chunk = self._buff.get()
            if chunk is None:
                return
            data = [chunk]
            while True:
                try:
                    chunk = self._buff.get(block=False)
                    if chunk is None:
                        return
                    data.append(chunk)
                except queue.Empty:
                    break
            yield b"".join(data)


# Initialize TTS Handler
tts_handler = None
enable_tts = False
tts_engine_info: Optional[Dict[str, Any]] = None

try:
    tts_handler = TTSHandler()
    enable_tts = os.getenv('ENABLE_TTS', 'false').lower() == 'true'
    
    if enable_tts:
        engine_info = tts_handler.get_engine_info()
        print(f"🔊 TTS සක්‍රිය: {engine_info['engine'].upper()} - {engine_info['voice']}")
        tts_engine_info = engine_info
        
except Exception as e:
    print(f"⚠️ TTS setup දෝෂයක්: {str(e)}")
    enable_tts = False
    tts_handler = None

def stream_transcribe(
    key,
    region,
    lang_codes="si-LK",
    device_id=None,
    show_lang=True,
    rate=16000,
    channels=1,
):
    """Start streaming transcription - Sinhala only with TTS"""

    print("\n" + "=" * 60)
    print("🇱🇰 සිංහල කථන හඳුනාගැනීම + AI + TTS")
    print("=" * 60)
    print(f"🎤 මයික්‍රොෆෝන්: සක්‍රිය")
    print(f"🎚️ සැම්පල් වේගය: {rate} Hz — නාලිකා {channels}")
    print(f"🌍 භාෂාව: සිංහල පමණක්")
    print(f"🤖 AI සහායක: {'සක්‍රිය' if enable_ai_responses else 'අක්‍රිය'}")
    print(f"🔊 සිංහල TTS: {'සක්‍රිය' if enable_tts else 'අක්‍රිය'}")
    print(f"📚 RAG දැනුම් පදනම: {'සක්‍රිය' if enable_rag else 'අක්‍රිය'}")
    if enable_ai_responses:
        current_model = model_name or os.getenv('OPENAI_MODEL', 'gpt-4o')
        print(f"🧠 AI මොඩලය: {current_model}")
    if enable_tts:
        voice_label = 'හඳුනා නැත'
        if tts_engine_info:
            voice_label = tts_engine_info.get('voice', voice_label)
        elif tts_handler:
            try:
                voice_label = tts_handler.get_engine_info().get('voice', voice_label)
            except Exception:
                pass

        print(f"🎵 TTS හඬ: {voice_label}")

        if tts_engine_info and tts_engine_info.get('engine') == 'gpt':
            tts_model_name = tts_engine_info.get('model', os.getenv('GPT_TTS_MODEL', 'gpt-4o-mini-tts'))
            audio_format = os.getenv('GPT_TTS_FORMAT', 'mp3')
            print(f"🎼 GPT Model: {tts_model_name} | Output: {audio_format}")
    if enable_rag:
        # Initialize RAG to show status
        if ensure_rag_resources():
            print(f"📖 දැනුම් ගබඩාව: {len(rag_metadata)} ලේඛන")
        else:
            print("⚠️ RAG index නොමැත - src/index_knowledge_base.py ධාවනය කරන්න")
    print("=" * 60)
    print("📢 සිංහලෙන් කතා කරන්න...")
    print("🎧 AI පිළිතුරු ශ්‍රවණය කරන්න...")
    print("🛑 නතර කිරීමට Ctrl+C ඔබන්න")
    print("=" * 60)

    now, tz_label, is_sunday = _get_colombo_now()
    readable_stamp = now.strftime("%Y-%m-%d %H:%M")
    day_name = now.strftime("%A")
    print(f"🕒 වර්තමාන වේලාව: {readable_stamp} ({tz_label}) — {day_name}")
    if is_sunday:
        print("📅 අද ඉරිදා වන නිසා කාර්යාලීය ශාඛා වසා ඇත. ඩිජිටල් සේවාවන් හෝ ATM විකල්ප යෝජනා කරන්න.")

    # Always attempt to auto-select an iPhone microphone when available (prioritize iPhone)
    selected_device = device_id
    device_name = None
    auto_selected = False
    pa = None

    try:
        pa = pyaudio.PyAudio()
        # Always look for iPhone first, with preference for Vichaksha Viduranga's iPhone
        if selected_device is None:
            vichaksha_device = None
            other_iphone_device = None
            
            for idx in range(pa.get_device_count()):
                info = pa.get_device_info_by_index(idx)
                device_name_lower = info.get("name", "").lower()
                
                # First priority: Vichaksha Viduranga's iPhone
                if "vichaksha viduranga" in device_name_lower and "iphone" in device_name_lower:
                    vichaksha_device = (idx, info.get("name"))
                # Second priority: Any other iPhone
                elif "iphone" in device_name_lower:
                    if other_iphone_device is None:  # Take the first iPhone found
                        other_iphone_device = (idx, info.get("name"))
            
            # Select device in order of preference
            if vichaksha_device:
                selected_device, device_name = vichaksha_device
                auto_selected = True
                print(f"🎯 Vichaksha's iPhone detected and selected!")
            elif other_iphone_device:
                selected_device, device_name = other_iphone_device
                auto_selected = True
        if selected_device is not None and device_name is None:
            info = pa.get_device_info_by_index(selected_device)
            device_name = info.get("name")
    except Exception as lookup_err:
        print(f"⚠️ මයික් භාවිත සඳහා උපකරණ පරීක්ෂණ දෝෂයක්: {lookup_err}")
    finally:
        if pa:
            pa.terminate()

    if selected_device is not None and device_name:
        if auto_selected:
            if "vichaksha viduranga" in device_name.lower():
                print(f"🎯 Vichaksha's iPhone (Priority): {device_name} (#{selected_device})")
            else:
                print(f"📱 iPhone මයික් (Default): {device_name} (#{selected_device})")
        else:
            print(f"🎤 තෝරාගත් උපකරණය: {device_name} (#{selected_device})")
    else:
        print("🎤 iPhone නොමැත - macOS Default මයික් භාවිතා කෙරේ")

    greeting_text = normalize_sinhala_text(WELCOME_PROMPT)
    print(f"📣 {greeting_text}")
    speak_sinhala_text(greeting_text, force=True, wait=True)  # Wait for welcome message to play completely

    # Configure speech recognition
    speech_key = key
    service_region = region

    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=service_region)
    speech_config.speech_recognition_language = lang_codes

    audio_stream = None
    audio_thread = None
    audio_stop_event = threading.Event()

    if selected_device is not None:
        chunk_size = max(320, int(rate / 10))
        audio_format = speechsdk.audio.AudioStreamFormat(
            samples_per_second=rate,
            bits_per_sample=16,
            channels=channels,
        )
        audio_stream = speechsdk.audio.PushAudioInputStream(stream_format=audio_format)
        audio_config = speechsdk.audio.AudioConfig(stream=audio_stream)

        def feed_device_audio():
            stream = None
            pa_local = pyaudio.PyAudio()
            try:
                stream = pa_local.open(
                    format=pyaudio.paInt16,
                    channels=channels,
                    rate=rate,
                    input=True,
                    frames_per_buffer=chunk_size,
                    input_device_index=selected_device,
                )
                while not audio_stop_event.is_set():
                    data = stream.read(chunk_size, exception_on_overflow=False)
                    if not data:
                        continue
                    try:
                        audio_stream.write(data)
                    except Exception:
                        break
            except Exception as mic_err:
                print(f"❌ මයික් දෝෂයක්: {mic_err}")
            finally:
                audio_stop_event.set()
                if stream:
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
                pa_local.terminate()
                try:
                    audio_stream.close()
                except Exception:
                    pass

        audio_thread = threading.Thread(target=feed_device_audio, daemon=True)
        audio_thread.start()
    else:
        audio_config = speechsdk.audio.AudioConfig(use_default_microphone=True)

    speech_recognizer = speechsdk.SpeechRecognizer(
        speech_config=speech_config,
        audio_config=audio_config,
    )

    speech_recognizer.recognizing.connect(lambda evt: on_recognizing(evt, show_lang))
    speech_recognizer.recognized.connect(lambda evt: on_recognized(evt, show_lang))
    speech_recognizer.canceled.connect(on_canceled)

    speech_recognizer.start_continuous_recognition()

    interrupted = False

    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        interrupted = True
        # Play farewell message immediately when user interrupts
        print(f"\n\n{FAREWELL_DISPLAY}")
        if tts_handler:
            try:
                # Ensure any current speech is stopped first
                if hasattr(tts_handler, 'interrupt_speech'):
                    tts_handler.interrupt_speech()
                # Speak the farewell message and wait for it to complete
                speak_sinhala_text(FAREWELL_TTS, force=True, wait=True)
            except Exception:
                pass
    finally:
        audio_stop_event.set()
        speech_recognizer.stop_continuous_recognition()
        if audio_stream:
            try:
                audio_stream.close()
            except Exception:
                pass
        if audio_thread and audio_thread.is_alive():
            audio_thread.join(timeout=1.0)
        
        # Clean up TTS handler
        if tts_handler and hasattr(tts_handler, 'cleanup'):
            try:
                tts_handler.cleanup()
            except Exception:
                pass

    if interrupted:
        raise KeyboardInterrupt

def speak_sinhala_text(text: str, *, force: bool = False, wait: bool = False):
    """Speak text using the configured TTS engine (Azure or GPT Voice)
    
    Args:
        text: Text to speak
        force: Force playback even if TTS is disabled
        wait: Wait for playback to complete (True for welcome/farewell, False for AI responses)
    """
    if ((not enable_tts) and not force) or not tts_handler or not text.strip():
        return

    try:
        clean_text = normalize_sinhala_text(text)
        if not clean_text:
            return
        
        # Use the unified TTS handler. Prioritize non-blocking "ultra_fast" method if available.
        if hasattr(tts_handler, 'speak_ultra_fast'):
            print("⚡ Using non-blocking TTS playback.")
            success = tts_handler.speak_ultra_fast(clean_text, wait_for_playback=wait)
        else:
            print("🔊 Using standard blocking TTS playback.")
            success = tts_handler.speak(clean_text)
        
        if success:
            print("🎵 කථනය සම්පූර්ණයි", flush=True)
        else:
            print("❌ TTS දෝෂයක්", flush=True)

    except Exception as e:
        print(f"\r❌ කථන දෝෂයක්: {str(e)}")


def clear_context():
    global _last_interim_display
    _last_interim_display = ""

def update_context_if_needed(user_input: str):
    global conversation_context
    trigger_words = ["tell me about", "explain", "now talk about", "regarding"]

    # Check if the input contains any trigger words
    if any(w in user_input.lower() for w in trigger_words):
        conversation_context = user_input
        print(f"🔄 Context updated to: {conversation_context}")

def main():
    """Main function"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Azure Speech-to-Text with Sinhala AI responses')
    default_rate = int(os.getenv('AZURE_INPUT_RATE', '16000'))
    default_channels = int(os.getenv('AZURE_INPUT_CHANNELS', '1'))
    parser.add_argument('--key', help='Azure Speech key (or set AZURE_SPEECH_KEY env var)')
    parser.add_argument('--region', help='Azure Speech region (or set AZURE_SPEECH_REGION env var)')
    parser.add_argument('--device', type=int, help='Audio device ID (optional)')
    parser.add_argument('--list-devices', action='store_true', help='List available audio devices')
    parser.add_argument('--rate', type=int, default=default_rate, help='Sample rate in Hz when using a custom mic (default: 16000)')
    parser.add_argument('--channels', type=int, default=default_channels, help='Channel count when using a custom mic (default: 1)')
    
    args = parser.parse_args()
    
    if args.list_devices:
        pa = pyaudio.PyAudio()
        list_devices(pa)
        pa.terminate()
        return
    
    # Get configuration from environment or command line
    key = args.key or os.getenv('AZURE_SPEECH_KEY')
    region = args.region or os.getenv('AZURE_SPEECH_REGION')
    lang_codes = os.getenv('AZURE_SPEECH_LANGS', 'si-LK')
    
    if not key or not region:
        print("❌ Azure Speech key සහ region අවශ්‍යයි!")
        print("💡 .env ගොනුවේ AZURE_SPEECH_KEY සහ AZURE_SPEECH_REGION සකසන්න")
        return
    
    try:
        # Fixed: Remove the 'languages' parameter, use 'lang_codes' instead
        stream_transcribe(
            key=key,
            region=region,
            lang_codes=lang_codes,
            device_id=args.device,
            show_lang=True,
            rate=args.rate,
            channels=args.channels,
        )
    except KeyboardInterrupt:
        # Farewell message is already handled in stream_transcribe
        pass
    except Exception as e:
        print(f"\n❌ දෝෂයක්: {str(e)}")
    finally:
        # Cleanup TTS handler
        if tts_handler:
            tts_handler.cleanup()

if __name__ == "__main__":
    base_path = "./Knowledge_base"
    main()
