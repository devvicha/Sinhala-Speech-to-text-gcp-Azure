"""
Ultra-Fast TTS Handler
Optimized for minimal latency with streaming and background processing
"""

import os
import asyncio
import threading
import time
from typing import Optional, Dict, Any
import re
import azure.cognitiveservices.speech as speechsdk
from openai import AsyncOpenAI
import tempfile
import subprocess
from pathlib import Path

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

class UltraFastTTSHandler:
    """Ultra-optimized TTS handler for minimal latency"""
    
    def __init__(self):
        self.tts_engine = os.getenv('TTS_ENGINE', 'azure').lower()
        self.azure_tts_voice = os.getenv('AZURE_TTS_VOICE', 'si-LK-ThiliniNeural')
        self.gpt_tts_voice = os.getenv('GPT_TTS_VOICE', 'alloy')
        self.gpt_tts_speed = float(os.getenv('GPT_TTS_SPEED', '1.3'))
        self.gpt_tts_model = os.getenv('GPT_TTS_MODEL', 'gpt-4o-mini-tts')
        self.gpt_tts_instructions = os.getenv(
            'GPT_TTS_INSTRUCTIONS',
            (
                "Voice: Warm, empathetic Sinhala banking advisor. Read every word from the "
                "customer-facing script with a calm, confident tone. Use complete sentences, "
                "gentle emphasis on key figures, and a moderate pace so every detail is audible."
            ),
        )
        self.gpt_tts_format = os.getenv('GPT_TTS_FORMAT', 'mp3')
        self.max_chunk_chars = int(os.getenv('GPT_TTS_CHUNK_CHARS', '380'))
        self._last_audio_bytes: Optional[bytes] = None
        self._last_audio_format: str = self.gpt_tts_format
        
        # Ultra-fast optimizations - no caching for maximum speed
        self._openai_client = None
        self._azure_synthesizer = None
        self._background_executor = None
        self._temp_dir = Path("/tmp/ultrafast_tts")
        self._temp_dir.mkdir(exist_ok=True)
        
        # Interrupt handling for conversational flow
        self._interrupt_flag = threading.Event()
        self._current_audio_process = None
        self._tts_lock = threading.Lock()
        self._is_speaking = False
        self._speech_start_time = None
        self._min_speech_duration = 2.0  # Minimum 2 seconds before allowing interrupt
        
        print(f"⚡ Ultra-Fast TTS: {self.tts_engine.upper()}")
        
        # Sinhala pronunciation mappings for better GPT TTS
        self.sinhala_phonetic_hints = {
            'ආයුබෝවන්': 'ආයුබෝවන් (ah-yu-bo-wan)',
            'ස්තූතියි': 'ස්තූතියි (stu-ti-yi)',
            'සමාවෙන්න': 'සමාවෙන්න (sa-ma-ven-na)',
            'ගිණුම': 'ගිණුම (gi-nu-ma)',
            'ශේෂය': 'ශේෂය (she-sha-ya)',
            'කාඩ්පත': 'කාඩ්පත (card-pa-tha)',
            'නැති': 'නැති (na-thi)',
            'අවශ්‍ය': 'අවශ්‍ය (a-wash-ya)',
            'ප්‍රශ්න': 'ප්‍රශ්න (prash-na)',
            'උදව්': 'උදව් (u-da-vu)',
        }
        
        # Pre-warm the engines
        self._prewarm_engines()
    
    def _prewarm_engines(self):
        """Pre-warm TTS engines for instant response"""
        if self.tts_engine == 'gpt':
            # Pre-initialize OpenAI client
            openai_api_key = os.getenv('OPENAI_API_KEY')
            if openai_api_key:
                self._openai_client = AsyncOpenAI(
                    api_key=openai_api_key,
                    max_retries=0,  # No retries for speed
                    timeout=5.0     # Very short timeout
                )
                print("⚡ GPT TTS Pre-warmed")
        
        elif self.tts_engine == 'azure':
            # Pre-initialize Azure TTS
            speech_key = os.getenv('AZURE_SPEECH_KEY')
            speech_region = os.getenv('AZURE_SPEECH_REGION')
            
            if speech_key and speech_region:
                speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)
                speech_config.speech_synthesis_voice_name = self.azure_tts_voice
                self._azure_synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config)
                print("⚡ Azure TTS Pre-warmed")
    
    def _has_sinhala(self, text: str) -> bool:
        """Detect if the text contains Sinhala characters"""
        return any(0x0D80 <= ord(char) <= 0x0DFF for char in text)

    def _prepare_text_for_gpt(self, text: str) -> str:
        """Apply Sinhala phonetic hints when needed"""
        if not text or not self._has_sinhala(text):
            return text

        enhanced = text
        for original, replacement in self.sinhala_phonetic_hints.items():
            if original in enhanced:
                enhanced = enhanced.replace(original, replacement)
        return enhanced

    def _build_gpt_instructions(self, text: str) -> str:
        """Compose GPT TTS instructions with Sinhala guidance"""
        base = self.gpt_tts_instructions.strip()
        if self._has_sinhala(text):
            return (
                base
                + " Highlight Sinhala vowel clarity and keep the tone energetic, confident, and supportive."
            )
        return base

    def _chunk_text(self, text: str) -> list[str]:
        """Split long responses into mouth-friendly chunks"""
        if not text:
            return []

        normalized = re.sub(r'\s+', ' ', text).strip()
        if not normalized:
            return []

        if len(normalized) <= self.max_chunk_chars:
            return [normalized]

        sentences = re.split(r'(?<=[\.\!\?\u0DF4])\s+', normalized)
        chunks: list[str] = []
        current = ""

        def flush_buffer(buffer: str):
            if buffer:
                chunks.append(buffer.strip())

        for sentence in sentences:
            if not sentence:
                continue

            candidate = sentence if not current else f"{current} {sentence}"
            if len(candidate) <= self.max_chunk_chars:
                current = candidate
                continue

            flush_buffer(current)

            if len(sentence) <= self.max_chunk_chars:
                current = sentence
                continue

            # Sentence itself is too long—fall back to word-based chunks
            words = sentence.split(' ')
            buffer = ""
            for word in words:
                if not word:
                    continue
                if not buffer:
                    buffer = word
                elif len(buffer) + len(word) + 1 <= self.max_chunk_chars:
                    buffer = f"{buffer} {word}"
                else:
                    flush_buffer(buffer)
                    buffer = word
            current = buffer

        flush_buffer(current)
        return chunks

    def _generate_audio_chunks(self, text: str) -> list[bytes]:
        """Generate audio bytes for each chunk so the full response is spoken"""
        normalized = re.sub(r'\s+', ' ', text or '').strip()
        if not normalized:
            return []

        chunk_texts = self._chunk_text(normalized)
        if not chunk_texts:
            return []

        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            print("⚠️ OPENAI_API_KEY not configured for GPT TTS")
            return []

        import openai as sync_openai

        sync_client = sync_openai.OpenAI(api_key=api_key)
        audio_segments: list[bytes] = []

        for chunk in chunk_texts:
            if self._interrupt_flag.is_set():
                break

            clean_text = self._prepare_text_for_gpt(chunk)
            try:
                response = sync_client.audio.speech.create(
                    model=self.gpt_tts_model,
                    voice=self.gpt_tts_voice,
                    input=clean_text,
                    response_format=self.gpt_tts_format,
                    speed=self.gpt_tts_speed,
                    timeout=8,
                )
            except Exception as err:
                print(f"⚠️ GPT TTS chunk error: {err}")
                break

            audio_segments.append(response.content)

        return audio_segments

    def _play_audio_chunk(self, audio_data: bytes, chunk_index: int, total_chunks: int) -> bool:
        """Play a single synthesized chunk while honoring interrupts"""
        if not audio_data:
            return False

        print(f"🎵 Playing audio chunk {chunk_index}/{total_chunks} ({len(audio_data)} bytes)")

        try:
            import pygame
            import io

            pygame.mixer.pre_init(frequency=22050, size=-16, channels=2, buffer=512)
            pygame.mixer.init()

            audio_buffer = io.BytesIO(audio_data)
            sound = pygame.mixer.Sound(audio_buffer)
            sound.play()

            while pygame.mixer.get_busy():
                if self._interrupt_flag.is_set():
                    minimum_elapsed = (
                        (time.time() - self._speech_start_time) >= self._min_speech_duration
                        if self._speech_start_time
                        else True
                    )
                    if minimum_elapsed:
                        sound.stop()
                        pygame.mixer.quit()
                        print("🛑 Audio interrupted")
                        return False
                time.sleep(0.05)

            pygame.mixer.quit()
            return True

        except Exception as e:
            print(f"⚠️ Direct pygame playback failed: {e}")
            self._try_fallback_audio_playback_from_memory(audio_data)
            return False
    
    def interrupt_speech(self):
        """Interrupt current speech playback with minimum duration protection"""
        interrupted = False
        with self._tts_lock:
            # Check if we should allow interrupt (after minimum duration)
            if self._speech_start_time and (time.time() - self._speech_start_time) < self._min_speech_duration:
                print(f"🔒 TTS protected (minimum {self._min_speech_duration}s)")
                return False
                
            if self._is_speaking or (self._current_audio_process and self._current_audio_process.poll() is None):
                self._interrupt_flag.set()
                interrupted = True
                
                # Kill current audio process if running
                if self._current_audio_process and self._current_audio_process.poll() is None:
                    try:
                        self._current_audio_process.terminate()
                        self._current_audio_process.wait(timeout=1)
                    except:
                        try:
                            self._current_audio_process.kill()
                        except:
                            pass
                
                # Also kill any afplay processes (macOS audio)
                try:
                    subprocess.run(['pkill', '-f', 'afplay'], 
                                 stdout=subprocess.DEVNULL, 
                                 stderr=subprocess.DEVNULL,
                                 timeout=1)
                except:
                    pass
                    
                self._current_audio_process = None
                self._is_speaking = False
                
                # Reset interrupt flag for next speech
                threading.Timer(0.1, lambda: self._interrupt_flag.clear()).start()
        
        if interrupted:
            print("🛑 TTS Interrupted")
        
        return interrupted
    
    def is_speaking(self) -> bool:
        """Check if TTS is currently speaking"""
        return self._is_speaking
    
    def speak_ultra_fast(self, text: str) -> bool:
        """Ultra-fast direct TTS - no caching, just GPT-4o-mini-TTS → speak"""
        if not text or not text.strip():
            return False
        
        # Only interrupt if something is currently speaking
        if self._is_speaking:
            self.interrupt_speech()
        
        start_time = time.time()
        
        with self._tts_lock:
            self._is_speaking = True
            self._speech_start_time = time.time()
            
            # Direct TTS - no caching, just generate and play immediately
            if self.tts_engine == 'gpt':
                threading.Thread(
                    target=self._direct_gpt_tts, 
                    args=(text,), 
                    daemon=True
                ).start()
            elif self.tts_engine == 'azure':
                threading.Thread(
                    target=self._background_azure_tts, 
                    args=(text,), 
                    daemon=True
                ).start()
            
    
    # Removed cached audio playback - using direct memory playback only
    
    # Removed old caching method - using direct TTS only
    
    def _sync_gpt_tts_with_cache(self, text: str, cache_key: str) -> Optional[str]:
        """Synchronous GPT TTS with caching - returns status marker"""
        try:
            if self._interrupt_flag.is_set():
                return "interrupted"

            audio_segments = self._generate_audio_chunks(text)
            if not audio_segments:
                return None

            self._last_audio_bytes = b"".join(audio_segments)
            self._last_audio_format = self.gpt_tts_format

            total_chunks = len(audio_segments)
            for idx, segment in enumerate(audio_segments, start=1):
                if not self._play_audio_chunk(segment, idx, total_chunks):
                    return "interrupted" if self._interrupt_flag.is_set() else None

            self._is_speaking = False
            print("⚡ GPT TTS Complete (memory)")
            return "memory_playback_complete"

        except Exception as e:
            print(f"⚠️ Sync GPT TTS error: {e}")
            raise  # Re-raise to trigger async fallback
    

    
    def _background_azure_tts(self, text: str):
        """Background Azure TTS processing"""
        try:
            if self._azure_synthesizer:
                result = self._azure_synthesizer.speak_text_async(text).get()
                if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                    print("⚡ Azure TTS Complete")
                else:
                    print(f"⚠️ Azure TTS issue: {result.reason}")
        except Exception as e:
            print(f"⚠️ Background Azure TTS error: {e}")
    
    # Removed old async method that created temporary files
    
    def speak_instant(self, text: str) -> bool:
        """Instant TTS response - returns immediately, audio plays in background"""
        return self.speak_ultra_fast(text)
    
    async def speak_fast_async(self, text: str) -> bool:
        """Fast async TTS - use direct method, no files"""
        # Just use the direct method - no need for separate async path
        return self.speak_ultra_fast(text)
    
    def get_engine_info(self) -> Dict[str, Any]:
        """Get engine information"""
        return {
            'engine': self.tts_engine,
            'voice': self.azure_tts_voice if self.tts_engine == 'azure' else self.gpt_tts_voice,
            'model': self.gpt_tts_model if self.tts_engine == 'gpt' else 'azure',
            'speed': self.gpt_tts_speed if self.tts_engine == 'gpt' else 1.0,
            'ultra_fast': True,
            'background_processing': True
        }

    def get_last_audio(self) -> Optional[Dict[str, Any]]:
        """Expose the last GPT audio payload for streaming back to clients."""
        if self.tts_engine != 'gpt' or self._last_audio_bytes is None:
            return None

        return {
            'data': self._last_audio_bytes,
            'format': self._last_audio_format,
            'model': self.gpt_tts_model,
            'voice': self.gpt_tts_voice,
            'speed': self.gpt_tts_speed,
        }
    
    def _try_fallback_audio_playback(self, audio_file: Path, audio_data: bytes):
        """Try alternative audio playback methods"""
        try:
            # Method 1: Use Python's pygame for reliable audio playback
            import pygame
            pygame.mixer.pre_init(frequency=22050, size=-16, channels=2, buffer=512)
            pygame.mixer.init()
            
            sound = pygame.mixer.Sound(str(audio_file))
            sound.play()
            
            # Wait for playback to complete with less aggressive interrupt checking
            while pygame.mixer.get_busy():
                if self._interrupt_flag.is_set():
                    sound.stop()
                    pygame.mixer.quit()
                    print("🛑 Pygame audio interrupted")
                    return
                time.sleep(0.2)  # Check less frequently for smoother playback
            
            pygame.mixer.quit()
            print("⚡ GPT TTS Complete (pygame)")
            return
        except Exception as e:
            print(f"⚠️ Pygame failed: {e}")
            pass
        
        try:
            # Method 2: Try QuickTime Player on macOS
            subprocess.run(['open', '-a', 'QuickTime Player', str(audio_file)], 
                         check=False, timeout=2)
            # Wait a bit for QuickTime to start
            time.sleep(1)
            print("⚡ GPT TTS Complete (QuickTime)")
            return
        except:
            pass
        
        try:
            # Method 3: Use macOS 'say' command as last resort
            # Extract text from filename or use a standard message
            subprocess.run(['say', '-v', 'Alex', '-r', '200', 'Audio message ready'], 
                         check=False, timeout=5)
            print("⚡ GPT TTS Complete (say fallback)")
        except:
            print("❌ All audio playback methods failed")

    def _try_fallback_audio_playback_from_memory(self, audio_data: bytes):
        """Try alternative audio playback methods - avoid files, use system 'say' as fallback"""
        self._is_speaking = True
        
        if not audio_data:
            print("⚠️ No audio data for fallback playback")
            self._is_speaking = False
            return
        
        print(f"🔄 Fallback: Pygame failed, using system 'say' command")
        
        # Use macOS 'say' command directly - no file creation needed
        try:
            subprocess.run(['say', '-v', 'Alex', '-r', '180', 'Audio message ready'], 
                         check=False, timeout=5)
            print("⚡ GPT TTS Complete (say fallback)")
        except Exception as e:
            print(f"❌ Fallback audio playback failed: {e}")
        
        finally:
            self._is_speaking = False

    def cleanup(self):
        """Cleanup resources - no cache or files to clean"""
        try:
            # Just ensure any audio is stopped
            if self._is_speaking:
                self.interrupt_speech()
                
            # Clean up temp directory (only if exists from fallback scenarios)
            if self._temp_dir.exists():
                for file in self._temp_dir.glob(f"*.{self.gpt_tts_format}"):
                    file.unlink(missing_ok=True)
                try:
                    self._temp_dir.rmdir()
                except:
                    pass
        except:
            pass
        print("🧹 Ultra-Fast TTS cleaned up")
    
    # Compatibility methods
    def speak(self, text: str) -> bool:
        return self.speak_ultra_fast(text)
    
    async def speak_async(self, text: str) -> bool:
        return await self.speak_fast_async(text)

    def _direct_gpt_tts(self, text: str):
        """Direct GPT TTS - generate and play immediately, chunking long scripts"""
        try:
            if self._interrupt_flag.is_set():
                self._is_speaking = False
                return

            audio_segments = self._generate_audio_chunks(text)
            if not audio_segments:
                self._is_speaking = False
                return

            self._last_audio_bytes = b"".join(audio_segments)
            self._last_audio_format = self.gpt_tts_format

            total_chunks = len(audio_segments)
            for idx, segment in enumerate(audio_segments, start=1):
                if self._interrupt_flag.is_set():
                    break

                played_ok = self._play_audio_chunk(segment, idx, total_chunks)
                if not played_ok:
                    if self._interrupt_flag.is_set():
                        self._is_speaking = False
                        return
                    # Fallback already attempted inside _play_audio_chunk
                    break

            self._is_speaking = False
            self._speech_start_time = None
            print("⚡ GPT TTS Complete (direct)")

        except Exception as e:
            self._is_speaking = False
            print(f"⚠️ Direct GPT TTS error: {e}")

# Quick test
async def test_ultra_fast():
    """Test ultra-fast TTS"""
    print("🚀 Ultra-Fast TTS Test")
    print("=" * 30)
    
    tts = UltraFastTTSHandler()
    print(f"Engine Info: {tts.get_engine_info()}")
    
    test_text = "ආයුබෝවන්. අතිවේගී TTS පරීක්ෂණයකි."
    
    print(f"Testing: {test_text}")
    
    # Test instant response
    start_time = time.time()
    success = tts.speak_instant(test_text)
    response_time = time.time() - start_time
    
    print(f"⚡ Response Time: {response_time*1000:.0f}ms")
    print(f"✅ Started: {success}")
    
    # Wait for audio to complete
    await asyncio.sleep(3)
    tts.cleanup()

if __name__ == "__main__":
    asyncio.run(test_ultra_fast())
