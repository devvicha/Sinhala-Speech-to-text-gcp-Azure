"""
TTS Handler Module
Supports both Azure TTS and OpenAI GPT Voice TTS
"""

import os
import asyncio
import io
import threading
from typing import Optional, Dict, Any
import azure.cognitiveservices.speech as speechsdk
from openai import AsyncOpenAI
import pyaudio
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

class TTSHandler:
    """Unified TTS handler that supports both Azure and GPT voice TTS"""
    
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
        
        # Initialize based on selected engine
        if self.tts_engine == 'azure':
            self._init_azure_tts()
        elif self.tts_engine == 'gpt':
            self._init_gpt_tts()
        else:
            raise ValueError(f"Unsupported TTS engine: {self.tts_engine}")
        
        # Initialize PyAudio for GPT voice playback
        self.pyaudio_instance = pyaudio.PyAudio()
        print(f"🔊 TTS Engine: {self.tts_engine.upper()}")
    
    def _init_azure_tts(self):
        """Initialize Azure TTS"""
        speech_key = os.getenv('AZURE_SPEECH_KEY')
        speech_region = os.getenv('AZURE_SPEECH_REGION')
        
        if not speech_key or not speech_region:
            raise ValueError("Azure Speech credentials not found in environment")
        
        speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=speech_region)
        speech_config.speech_synthesis_voice_name = self.azure_tts_voice
        
        # Use default audio output (simpler and more reliable)
        self.azure_synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config)
        print(f"🎙️ Azure TTS Voice: {self.azure_tts_voice}")
    
    def _init_gpt_tts(self):
        """Initialize OpenAI GPT Voice TTS"""
        openai_api_key = os.getenv('OPENAI_API_KEY')
        
        if not openai_api_key:
            raise ValueError("OpenAI API key not found in environment")
        
        self.openai_client = AsyncOpenAI(api_key=openai_api_key)
        print(
            "🎙️ GPT TTS Voice: "
            f"{self.gpt_tts_voice} (Model: {self.gpt_tts_model}, "
            f"Speed: {self.gpt_tts_speed}x, Format: {self.gpt_tts_format})"
        )

    def _prepare_text_for_gpt(self, text: str) -> str:
        """Prepare text for GPT TTS by adding Sinhala phonetic hints when needed"""
        if not text:
            return text

        has_sinhala = any(0x0D80 <= ord(char) <= 0x0DFF for char in text)
        if has_sinhala:
            return self._add_phonetic_hints(text)
        return text

    def _build_gpt_instructions(self, text: str) -> str:
        """Compose instruction string for GPT TTS calls"""
        base_instructions = self.gpt_tts_instructions.strip()
        has_sinhala = any(0x0D80 <= ord(char) <= 0x0DFF for char in text)

        if has_sinhala:
            sinhala_guidance = (
                " Emphasize accurate Sinhala pronunciation with clear vowels and natural banking"
                " cadence. Keep the delivery energetic and confident."
            )
            return base_instructions + sinhala_guidance
        return base_instructions
    
    def _add_phonetic_hints(self, sinhala_text: str) -> str:
        """Add phonetic hints for common Sinhala banking terms"""
        # Common banking terms with phonetic guidance
        phonetic_replacements = {
            'ආයුබෝවන්': 'ආයුබෝවන් (ah-yu-bo-wan)',
            'සම්පත්': 'සම්පත් (sam-path)',
            'බැංකුව': 'බැංකුව (bank-u-wa)',
            'ගිණුම': 'ගිණුම (gi-nu-ma)',
            'ශේෂය': 'ශේෂය (she-sha-ya)',
            'ස්තූතියි': 'ස්තූතියි (stu-ti-yi)',
            'සහාය': 'සහාය (sa-ha-ya)',
            'සේවය': 'සේවය (se-wa-ya)',
        }
        
        enhanced_text = sinhala_text
        for sinhala, phonetic in phonetic_replacements.items():
            if sinhala in enhanced_text:
                enhanced_text = enhanced_text.replace(sinhala, phonetic)
        
        return enhanced_text
    
    def speak_azure(self, text: str) -> bool:
        """Speak text using Azure TTS"""
        try:
            result = self.azure_synthesizer.speak_text_async(text).get()
            
            if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                print(f"🔊 Azure TTS: '{text}'")
                return True
            elif result.reason == speechsdk.ResultReason.Canceled:
                cancellation_details = result.cancellation_details
                print(f"❌ Azure TTS canceled: {cancellation_details.reason}")
                if cancellation_details.error_details:
                    print(f"Error details: {cancellation_details.error_details}")
                return False
            else:
                print(f"❌ Azure TTS failed with reason: {result.reason}")
                return False
                
        except Exception as e:
            print(f"❌ Azure TTS error: {e}")
            return False
    
    async def synthesize_gpt_audio(self, text: str) -> Optional[bytes]:
        """Generate audio bytes using OpenAI GPT Voice TTS"""
        if not text or not text.strip():
            return None

        enhanced_text = self._prepare_text_for_gpt(text)
        instructions = self._build_gpt_instructions(text)

        try:
            async with self.openai_client.audio.speech.with_streaming_response.create(
                model=self.gpt_tts_model,
                voice=self.gpt_tts_voice,
                input=enhanced_text,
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
            return audio_data

        except Exception as e:
            print(f"❌ GPT Voice synthesis error: {e}")
            return None

    async def speak_gpt_voice(self, text: str) -> bool:
        """Speak text using OpenAI GPT Voice TTS"""
        audio_data = await self.synthesize_gpt_audio(text)
        if not audio_data:
            return False

        await self._play_audio_async(audio_data)
        print(f"🔊 GPT Voice TTS: '{text}'")
        return True
    
    async def _play_audio_async(self, audio_data: bytes):
        """Play audio data asynchronously using PyAudio"""
        def play_audio():
            try:
                import tempfile
                import subprocess

                suffix = f".{self.gpt_tts_format}"
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_file:
                    tmp_file.write(audio_data)
                    tmp_file.flush()
                    
                    # Use system audio player (works on macOS)
                    subprocess.run(['afplay', tmp_file.name], check=True)
                    
                    # Clean up
                    os.unlink(tmp_file.name)
                    
            except Exception as e:
                print(f"❌ Audio playback error: {e}")
        
        # Run audio playback in a separate thread
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, play_audio)
    
    def speak(self, text: str) -> bool:
        """Unified speak method that routes to the configured TTS engine"""
        if not text or not text.strip():
            return False
        
        if self.tts_engine == 'azure':
            return self.speak_azure(text)
        elif self.tts_engine == 'gpt':
            # Run async GPT voice in sync context
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # If we're already in an async context, create a new task
                    task = asyncio.create_task(self.speak_gpt_voice(text))
                    return True  # Return immediately, audio will play in background
                else:
                    return loop.run_until_complete(self.speak_gpt_voice(text))
            except RuntimeError:
                # Create new event loop if none exists
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                return loop.run_until_complete(self.speak_gpt_voice(text))
        else:
            print(f"❌ Unknown TTS engine: {self.tts_engine}")
            return False
    
    async def speak_async(self, text: str) -> bool:
        """Async version of speak method"""
        if not text or not text.strip():
            return False
        
        if self.tts_engine == 'azure':
            # Run Azure TTS in thread pool to avoid blocking
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, self.speak_azure, text)
        elif self.tts_engine == 'gpt':
            return await self.speak_gpt_voice(text)
        else:
            print(f"❌ Unknown TTS engine: {self.tts_engine}")
            return False
    
    def get_engine_info(self) -> Dict[str, Any]:
        """Get information about the current TTS engine"""
        info = {
            'engine': self.tts_engine,
            'voice': self.azure_tts_voice if self.tts_engine == 'azure' else self.gpt_tts_voice
        }
        
        if self.tts_engine == 'gpt':
            info['speed'] = self.gpt_tts_speed
            info['model'] = self.gpt_tts_model
            
        return info

    def get_last_audio(self) -> Optional[Dict[str, Any]]:
        """Return the most recent GPT TTS audio payload for backend streaming."""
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
        """Clean up resources"""
        if hasattr(self, 'pyaudio_instance'):
            self.pyaudio_instance.terminate()
        print("🧹 TTS Handler cleaned up")

# Test function
async def test_tts():
    """Test function for TTS handler"""
    print("🧪 Testing TTS Handler...")
    
    tts = TTSHandler()
    print(f"Engine Info: {tts.get_engine_info()}")
    
    # Test speech
    test_text = "Hello, this is a test of the TTS system."
    if tts.tts_engine == 'azure':
        # Test with Sinhala text for Azure
        test_text = "ආයුබෝවන්. මේ TTS පද්ධතියේ පරීක්ෂණයකි."
    
    success = await tts.speak_async(test_text)
    print(f"TTS Test Result: {'✅ Success' if success else '❌ Failed'}")
    
    tts.cleanup()

if __name__ == "__main__":
    asyncio.run(test_tts())
