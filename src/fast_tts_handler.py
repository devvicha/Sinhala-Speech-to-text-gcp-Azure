"""
Fast TTS Handler Module
Optimized for quick response times with connection pooling and caching
"""

import os
import asyncio
import io
import threading
import time
from typing import Optional, Dict, Any
import azure.cognitiveservices.speech as speechsdk
from openai import AsyncOpenAI
import pyaudio
from dotenv import load_dotenv
import subprocess
from pathlib import Path

# Load environment variables
load_dotenv()

class FastTTSHandler:
    """Optimized TTS handler for fast response times"""
    
    def __init__(self):
        self.tts_engine = os.getenv('TTS_ENGINE', 'azure').lower()
        self.azure_tts_voice = os.getenv('AZURE_TTS_VOICE', 'si-LK-ThiliniNeural')
        self.gpt_tts_voice = os.getenv('GPT_TTS_VOICE', 'alloy')
        self.gpt_tts_speed = float(os.getenv('GPT_TTS_SPEED', '1.0'))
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
        self._last_audio_bytes: Optional[bytes] = None
        self._last_audio_format: str = self.gpt_tts_format
        
        # Performance optimizations
        self._client_initialized = False
        self._azure_initialized = False
        self._openai_client = None
        self._azure_synthesizer = None
        self._connection_pool_size = 3
        
        print(f"🚀 Fast TTS Handler: {self.tts_engine.upper()}")
        
        # Pre-initialize the selected engine
        if self.tts_engine == 'azure':
            self._init_azure_tts()
        elif self.tts_engine == 'gpt':
            self._init_gpt_tts()
    
    def _init_azure_tts(self):
        """Initialize Azure TTS with optimizations"""
        if self._azure_initialized:
            return
            
        speech_key = os.getenv('AZURE_SPEECH_KEY')
        speech_region = os.getenv('AZURE_SPEECH_REGION')
        
        if not speech_key or not speech_region:
            raise ValueError("Azure Speech credentials not found in environment")
        
        speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)
        speech_config.speech_synthesis_voice_name = self.azure_tts_voice
        
        # Optimize for speed
        speech_config.set_property(speechsdk.PropertyId.SpeechServiceConnection_SynthesisCacheTtl, "3600")
        speech_config.set_property(speechsdk.PropertyId.SpeechServiceConnection_InitialSilenceTimeoutMs, "3000")
        
        # Use default audio output for fastest processing
        self._azure_synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config)
        self._azure_initialized = True
        print(f"⚡ Azure TTS Ready: {self.azure_tts_voice}")
    
    def _init_gpt_tts(self):
        """Initialize OpenAI GPT Voice TTS with connection pooling"""
        if self._client_initialized:
            return
            
        openai_api_key = os.getenv('OPENAI_API_KEY')
        
        if not openai_api_key:
            raise ValueError("OpenAI API key not found in environment")
        
        # Initialize with connection limits for better performance
        self._openai_client = AsyncOpenAI(
            api_key=openai_api_key,
            max_retries=2,
            timeout=10.0  # Shorter timeout for faster failure/retry
        )
        self._client_initialized = True
        print(
            "⚡ GPT TTS Ready: "
            f"{self.gpt_tts_voice} (Model: {self.gpt_tts_model}, "
            f"Speed: {self.gpt_tts_speed}x, Format: {self.gpt_tts_format})"
        )
    
    def speak_azure_fast(self, text: str) -> bool:
        """Optimized Azure TTS"""
        if not self._azure_initialized:
            self._init_azure_tts()
            
        try:
            start_time = time.time()
            
            # Use simple text instead of SSML for faster processing
            result = self._azure_synthesizer.speak_text_async(text).get()
            
            if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                elapsed = time.time() - start_time
                print(f"⚡ Azure TTS: {elapsed:.2f}s")
                return True
            else:
                print(f"❌ Azure TTS failed: {result.reason}")
                return False
                
        except Exception as e:
            print(f"❌ Azure TTS error: {e}")
            return False
    
    async def speak_gpt_fast(self, text: str) -> bool:
        """Optimized GPT Voice TTS"""
        if not self._client_initialized:
            self._init_gpt_tts()
        
        if not text or not text.strip():
            return False

        try:
            start_time = time.time()
            processed_text = self._fast_text_prep(text)
            instructions = self._build_gpt_instructions(text)

            async with self._openai_client.audio.speech.with_streaming_response.create(
                model=self.gpt_tts_model,
                voice=self.gpt_tts_voice,
                input=processed_text,
                instructions=instructions,
                response_format=self.gpt_tts_format,
                speed=self.gpt_tts_speed,
            ) as response:
                audio_chunks = []
                async for chunk in response.aiter_bytes():
                    audio_chunks.append(chunk)

            audio_data = b"".join(audio_chunks)
            self._last_audio_bytes = audio_data
            self._last_audio_format = self.gpt_tts_format

            await self._fast_audio_playback(audio_data)

            elapsed = time.time() - start_time
            print(f"⚡ GPT TTS: {elapsed:.2f}s")
            return True

        except Exception as e:
            print(f"❌ GPT TTS error: {e}")
            return False
    
    def _fast_text_prep(self, text: str) -> str:
        """Fast text preparation with light Sinhala guidance"""
        if not text:
            return text

        has_sinhala = any(0x0D80 <= ord(char) <= 0x0DFF for char in text)
        if has_sinhala:
            return self._add_phonetic_hints(text)
        return text

    def _build_gpt_instructions(self, text: str) -> str:
        """Compose instructions for GPT TTS calls"""
        base = self.gpt_tts_instructions.strip()
        has_sinhala = any(0x0D80 <= ord(char) <= 0x0DFF for char in text)
        if has_sinhala:
            return (
                base
                + " Emphasize clear Sinhala pronunciation with bright, motivational energy."
            )
        return base

    def _add_phonetic_hints(self, text: str) -> str:
        """Add basic phonetic cues for Sinhala banking words"""
        phonetic_replacements = {
            'ආයුබෝවන්': 'ආයුබෝවන් (ah-yu-bo-wan)',
            'සම්පත්': 'සම්පත් (sam-path)',
            'බැංකුව': 'බැංකුව (bank-u-wa)',
            'ගිණුම': 'ගිණුම (gi-nu-ma)',
            'ශේෂය': 'ශේෂය (she-sha-ya)',
            'ස්තූතියි': 'ස්තූතියි (stu-ti-yi)',
        }
        enhanced = text
        for original, replacement in phonetic_replacements.items():
            if original in enhanced:
                enhanced = enhanced.replace(original, replacement)
        return enhanced
    
    async def _fast_audio_playback(self, audio_data: bytes):
        """Fast audio playback using system audio player"""
        try:
            temp_file = Path(f"/tmp/tts_audio.{self.gpt_tts_format}")

            with open(temp_file, 'wb') as f:
                f.write(audio_data)
            
            # Play using afplay (fastest on macOS)
            process = await asyncio.create_subprocess_exec(
                'afplay', str(temp_file),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL
            )
            await process.wait()
            
            # Clean up
            temp_file.unlink(missing_ok=True)
            
        except Exception as e:
            print(f"⚠️ Fast playback failed: {e}, trying fallback...")
            # Fallback to basic playback if needed
            await self._fallback_playback(audio_data)
    
    async def _fallback_playback(self, audio_data: bytes):
        """Fallback audio playback method"""
        try:
            import tempfile
            suffix = f".{self.gpt_tts_format}"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_file:
                tmp_file.write(audio_data)
                tmp_file.flush()
                
                # Use system player
                subprocess.run(['afplay', tmp_file.name], check=True)
                os.unlink(tmp_file.name)
                
        except Exception as e:
            print(f"❌ Audio playback failed: {e}")
    
    def speak_fast(self, text: str) -> bool:
        """Fast synchronous speak method"""
        if not text or not text.strip():
            return False
        
        if self.tts_engine == 'azure':
            return self.speak_azure_fast(text)
        elif self.tts_engine == 'gpt':
            # Run async method in sync context
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # Create task for background execution
                    task = asyncio.create_task(self.speak_gpt_fast(text))
                    return True  # Return immediately
                else:
                    return loop.run_until_complete(self.speak_gpt_fast(text))
            except RuntimeError:
                # Create new event loop
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    return loop.run_until_complete(self.speak_gpt_fast(text))
                finally:
                    loop.close()
        else:
            print(f"❌ Unknown TTS engine: {self.tts_engine}")
            return False
    
    async def speak_fast_async(self, text: str) -> bool:
        """Fast async speak method"""
        if not text or not text.strip():
            return False
        
        if self.tts_engine == 'azure':
            # Run Azure TTS in thread pool
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, self.speak_azure_fast, text)
        elif self.tts_engine == 'gpt':
            return await self.speak_gpt_fast(text)
        else:
            print(f"❌ Unknown TTS engine: {self.tts_engine}")
            return False
    
    def get_engine_info(self) -> Dict[str, Any]:
        """Get engine information"""
        info = {
            'engine': self.tts_engine,
            'voice': self.azure_tts_voice if self.tts_engine == 'azure' else self.gpt_tts_voice,
            'optimized': True,
            'fast_mode': True
        }
        
        if self.tts_engine == 'gpt':
            info['speed'] = self.gpt_tts_speed
            info['model'] = self.gpt_tts_model
        
        return info

    def get_last_audio(self) -> Optional[Dict[str, Any]]:
        """Expose the last synthesized GPT audio clip for downstream streaming."""
        if self.tts_engine != 'gpt' or self._last_audio_bytes is None:
            return None

        return {
            'data': self._last_audio_bytes,
            'format': self._last_audio_format,
            'model': self.gpt_tts_model,
            'voice': self.gpt_tts_voice,
            'speed': self.gpt_tts_speed,
        }
    
    def cleanup(self):
        """Fast cleanup"""
        print("🧹 Fast TTS Handler cleaned up")
    
    # Compatibility methods
    def speak(self, text: str) -> bool:
        """Compatibility method - delegates to fast speak"""
        return self.speak_fast(text)
    
    async def speak_async(self, text: str) -> bool:
        """Compatibility method - delegates to fast async speak"""
        return await self.speak_fast_async(text)

# Test function
async def test_fast_tts():
    """Test fast TTS performance"""
    print("🚀 Fast TTS Performance Test")
    print("=" * 40)
    
    tts = FastTTSHandler()
    engine_info = tts.get_engine_info()
    print(f"Engine: {engine_info}")
    
    # Test different text lengths
    test_cases = [
        "ආයුබෝවන්",  # Short
        "ස්තූතියි. ඔබේ ගනුදෙනුව සාර්ථකයි.",  # Medium
        "ආයුබෝවන්. සම්පත් බැංකුවේ AI සහායකයා ලෙස ඔබට සේවය කිරීමට සුදානමිනි."  # Long
    ]
    
    for i, text in enumerate(test_cases, 1):
        print(f"\n🧪 Test {i}: {text}")
        start_time = time.time()
        
        success = await tts.speak_fast_async(text)
        
        total_time = time.time() - start_time
        print(f"📊 Total Time: {total_time:.2f}s - {'✅' if success else '❌'}")
        
        if i < len(test_cases):
            await asyncio.sleep(1)  # Brief pause between tests
    
    tts.cleanup()
    print("\n🎉 Fast TTS Test Complete!")

if __name__ == "__main__":
    asyncio.run(test_fast_tts())
