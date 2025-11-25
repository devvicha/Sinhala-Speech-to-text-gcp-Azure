#!/usr/bin/env python3
"""
Gemini TTS Handler for Voice Assistant
Integrates Google Gemini 2.5 Pro Preview TTS into the voice pipeline
"""

import os
import json
import base64
import wave
import tempfile
import threading
from pathlib import Path
from typing import Optional, Dict, Any

import requests
import pyaudio


class GeminiTTSHandler:
    """Handler for Gemini TTS that integrates with the voice assistant pipeline"""

    def __init__(self):
        """Initialize the Gemini TTS handler"""
        self.api_key = os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError("GOOGLE_API_KEY not set in environment")

        self.model_name = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-pro-preview-tts")
        # Default Gemini voice: 'kore' (can be overridden via GEMINI_TTS_VOICE env var)
        self.voice_name = os.getenv("GEMINI_TTS_VOICE", "kore")
        self.api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"

        # Audio playback settings
        self.sample_rate = 24000  # Gemini outputs 24kHz
        self.channels = 1  # Mono
        self.sample_width = 2  # 16-bit PCM

        # Playback thread management
        self.playback_thread = None
        self.stop_playback_event = threading.Event()

        print(f"🎤 Gemini TTS initialized: {self.model_name} with voice {self.voice_name}")

    def get_engine_info(self) -> Dict[str, Any]:
        """Get information about the TTS engine"""
        return {
            "engine": "gemini",
            "model": self.model_name,
            "voice": self.voice_name,
            "sample_rate": self.sample_rate,
            "channels": self.channels
        }

    def generate_speech(self, text: str) -> Optional[bytes]:
        """
        Generate speech audio from text using Gemini TTS API.
        This implementation is based on the user-provided working script.

        Args:
            text: The text to convert to speech.

        Returns:
            Raw audio bytes (PCM format) or None if failed.
        """
        if not text or not text.strip():
            print("❌ No text provided for speech generation.")
            return None

        headers = {"Content-Type": "application/json"}
        payload = {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "response_modalities": ["AUDIO"],
                "speech_config": {
                    "voice_config": {"prebuilt_voice_config": {"voice_name": self.voice_name}}
                },
            },
        }

        try:
            print(f"🔊 Requesting speech from Gemini for: '{text[:30]}...'")
            response = requests.post(
                f"{self.api_url}?key={self.api_key}",
                headers=headers,
                json=payload,
                timeout=60,
            )

            if response.status_code != 200:
                print(f"❌ Gemini TTS API error: {response.status_code}")
                print(f"   Response: {response.text}")
                return None

            response_data = response.json()

            candidates = response_data.get("candidates", [])
            if not candidates:
                print("❌ No candidates in Gemini response.")
                return None

            for candidate in candidates:
                content = candidate.get("content", {})
                parts = content.get("parts", [])
                for part in parts:
                    if "inlineData" in part:
                        audio_b64 = part["inlineData"].get("data", "")
                        if audio_b64:
                            print("✅ Received audio data from Gemini.")
                            return base64.b64decode(audio_b64)

            print("❌ No audio data found in Gemini response parts.")
            return None

        except requests.exceptions.Timeout:
            print("❌ Gemini TTS request timed out.")
            return None
        except Exception as e:
            print(f"❌ An unexpected error occurred during Gemini API call: {e}")
            import traceback
            traceback.print_exc()
            return None

    def play_audio(self, audio_bytes: bytes):
        """
        Play audio bytes by first saving them to a temporary WAV file.
        Creates a fresh PyAudio instance to avoid conflicts with microphone.

        Args:
            audio_bytes: Raw PCM audio data to play.
        """
        if not audio_bytes:
            print("❌ No audio bytes to play.")
            return

        with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp_file:
            tmp_filename = tmp_file.name

        # Create new PyAudio instance for this playback
        audio = None
        stream = None
        
        try:
            # Clear the stop event before starting playback
            self.stop_playback_event.clear()
            
            # Write the raw PCM data to a proper WAV file
            with wave.open(tmp_filename, "wb") as wf:
                wf.setnchannels(self.channels)
                wf.setsampwidth(self.sample_width)
                wf.setframerate(self.sample_rate)
                wf.writeframes(audio_bytes)
            print(f"📝 Saved temporary WAV file: {tmp_filename}")

            # Create fresh PyAudio instance for playback (avoid mic conflicts)
            audio = pyaudio.PyAudio()
            
            # Play the created WAV file
            with wave.open(tmp_filename, 'rb') as wf:
                stream = audio.open(
                    format=audio.get_format_from_width(wf.getsampwidth()),
                    channels=wf.getnchannels(),
                    rate=wf.getframerate(),
                    output=True
                )

                print("▶️ Starting playback...")
                chunk_size = 1024
                data = wf.readframes(chunk_size)
                while data and not self.stop_playback_event.is_set():
                    stream.write(data)
                    data = wf.readframes(chunk_size)

                if self.stop_playback_event.is_set():
                    print("⏹️ Playback interrupted.")
                else:
                    print("✅ Playback finished successfully.")

        except Exception as e:
            print(f"❌ Error during audio playback: {e}")
            import traceback
            traceback.print_exc()
        finally:
            # Clean up stream and PyAudio instance
            if stream:
                try:
                    stream.stop_stream()
                    stream.close()
                except:
                    pass
            if audio:
                try:
                    audio.terminate()
                except:
                    pass
            
            # Clean up the temporary file
            if os.path.exists(tmp_filename):
                try:
                    os.remove(tmp_filename)
                    print(f"🗑️ Removed temporary file: {tmp_filename}")
                except:
                    pass

    def speak(self, text: str) -> bool:
        """
        Generate and play speech from text

        Args:
            text: The text to speak

        Returns:
            True if successful, False otherwise
        """
        try:
            # Stop any current playback
            self.interrupt_speech()

            # Generate audio
            audio_bytes = self.generate_speech(text)
            if not audio_bytes:
                return False

            # Play audio in a separate thread
            self.playback_thread = threading.Thread(
                target=self.play_audio,
                args=(audio_bytes,),
                daemon=True
            )
            self.playback_thread.start()

            # Wait for playback to complete
            self.playback_thread.join(timeout=30)

            return True

        except Exception as e:
            print(f"❌ Speak error: {e}")
            return False

    def speak_ultra_fast(self, text: str) -> bool:
        """
        Ultra-fast speech generation (async playback)
        For compatibility with ultra_fast_tts interface

        Args:
            text: The text to speak

        Returns:
            True if generation started successfully
        """
        try:
            # Stop any current playback
            self.interrupt_speech()

            # Generate audio
            audio_bytes = self.generate_speech(text)
            if not audio_bytes:
                return False

            # Start playback in background without waiting
            self.playback_thread = threading.Thread(
                target=self.play_audio,
                args=(audio_bytes,),
                daemon=True
            )
            self.playback_thread.start()

            return True

        except Exception as e:
            print(f"❌ Ultra-fast speak error: {e}")
            return False

    def interrupt_speech(self):
        """Interrupt any current speech playback"""
        self.stop_playback_event.set()

        # Wait for playback thread to finish
        if self.playback_thread and self.playback_thread.is_alive():
            self.playback_thread.join(timeout=0.5)

    def cleanup(self):
        """Clean up resources"""
        try:
            self.interrupt_speech()
        except Exception as e:
            print(f"⚠️ Cleanup error: {e}")


# Test function
def test_gemini_tts():
    """Test the Gemini TTS handler"""
    print("🧪 Testing Gemini TTS Handler")
    print("=" * 60)

    try:
        handler = GeminiTTSHandler()

        # Get engine info
        info = handler.get_engine_info()
        print(f"Engine: {info['engine']}")
        print(f"Model: {info['model']}")
        print(f"Voice: {info['voice']}")
        print()

        # Test with Sinhala text
        sinhala_text = "ආයුබෝවන්! මම සම්පත් බැංකුවේ AI සහායකයා."
        print(f"Testing with Sinhala: {sinhala_text}")

        success = handler.speak(sinhala_text)

        if success:
            print("✅ Test successful!")
        else:
            print("❌ Test failed!")

        handler.cleanup()

    except Exception as e:
        print(f"❌ Test error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    # Load environment variables
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).parent.parent / '.env')

    test_gemini_tts()
