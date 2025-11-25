#!/usr/bin/env python3
"""
Ultra-Optimized Gemini TTS Handler with RAM Caching & Instant Playback
Features:
- RAM-based audio cache for instant playback
- Async generation with immediate playback start
- Direct PyAudio streaming (no temp files)
- Pre-warmed common responses
- Configurable cache size and TTL
"""

import os
import json
import base64
import wave
import io
import threading
import hashlib
import time
from pathlib import Path
from typing import Optional, Dict, Any
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, Future

import requests
import pyaudio


class LRUCache:
    """Thread-safe LRU cache for audio data"""

    def __init__(self, max_size: int = 50):
        self.cache = OrderedDict()
        self.max_size = max_size
        self.lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Optional[bytes]:
        """Get audio from cache"""
        with self.lock:
            if key in self.cache:
                self.hits += 1
                # Move to end (most recently used)
                self.cache.move_to_end(key)
                return self.cache[key]
            self.misses += 1
            return None

    def put(self, key: str, value: bytes):
        """Put audio into cache"""
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
            else:
                self.cache[key] = value
                if len(self.cache) > self.max_size:
                    # Remove least recently used
                    self.cache.popitem(last=False)

    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics"""
        with self.lock:
            total = self.hits + self.misses
            hit_rate = (self.hits / total * 100) if total > 0 else 0
            return {
                "size": len(self.cache),
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": f"{hit_rate:.1f}%"
            }


class OptimizedGeminiTTSHandler:
    """Ultra-optimized Gemini TTS handler with RAM caching"""

    def __init__(self):
        """Initialize the optimized Gemini TTS handler"""
        self.api_key = os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError("GOOGLE_API_KEY not set in environment")

        self.model_name = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
        self.voice_name = os.getenv("GEMINI_TTS_VOICE", "kore")
        self.api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent"

        # Audio settings
        self.sample_rate = 24000  # Gemini outputs 24kHz
        self.channels = 1  # Mono
        self.sample_width = 2  # 16-bit PCM

        # Cache settings
        cache_size = int(os.getenv("TTS_CACHE_SIZE", "50"))
        self.audio_cache = LRUCache(max_size=cache_size)

        # Playback management
        self.current_playback_thread: Optional[threading.Thread] = None
        self.stop_playback_event = threading.Event()
        self.playback_lock = threading.Lock()

        # Thread pool for async generation
        self.executor = ThreadPoolExecutor(max_workers=2)

        # Pre-warm common phrases
        self._prewarm_cache()

        print(f"⚡ Optimized Gemini TTS initialized: {self.model_name} with voice {self.voice_name}")
        print(f"💾 Cache size: {cache_size} entries")

    def _prewarm_cache(self):
        """Pre-generate and cache common banking responses"""
        common_phrases = [
            "ආයුබෝවන්, සම්පත් බැංකුවට ඔබව සාදරයෙන් පිළිගන්නෙමු.",
            "මම ඔබට සහාය දැක්වීමට සිටිමි.",
            "කරුණාකර රැඳී සිටින්න.",
            "ඔබේ ගිණුම් තොරතුරු පරීක්ෂා කරමින්.",
            "තවත් කිසිවක් සඳහා මට උදව් කළ හැකිද?",
            "ස්තූතියි, සුබ දවසක්!",
        ]

        # Pre-generate in background (don't block initialization)
        def prewarm():
            for phrase in common_phrases:
                try:
                    self._generate_and_cache(phrase)
                    time.sleep(0.5)  # Rate limiting
                except Exception as e:
                    print(f"⚠️ Pre-warm failed for '{phrase[:20]}...': {e}")

        # Run pre-warming in background
        threading.Thread(target=prewarm, daemon=True).start()

    def _get_cache_key(self, text: str) -> str:
        """Generate cache key from text"""
        # Use SHA256 hash to create a consistent key
        return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]

    def _generate_and_cache(self, text: str) -> Optional[bytes]:
        """Generate speech and cache it"""
        cache_key = self._get_cache_key(text)

        # Check cache first
        cached_audio = self.audio_cache.get(cache_key)
        if cached_audio:
            print(f"✨ Cache HIT for '{text[:30]}...'")
            return cached_audio

        print(f"🔊 Cache MISS - Requesting from Gemini: '{text[:30]}...'")

        # Generate new audio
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

        # Retry logic for timeouts
        max_retries = 2
        retry_delay = 1.0
        
        for attempt in range(max_retries + 1):
            try:
                response = requests.post(
                    f"{self.api_url}?key={self.api_key}",
                    headers=headers,
                    json=payload,
                    timeout=120,  # Increased from 60 to 120 seconds
                )

                if response.status_code != 200:
                    print(f"❌ Gemini API error: {response.status_code}")
                    if attempt < max_retries:
                        print(f"   Retrying in {retry_delay}s... (attempt {attempt + 1}/{max_retries})")
                        time.sleep(retry_delay)
                        continue
                    return None

                response_data = response.json()
                candidates = response_data.get("candidates", [])

                for candidate in candidates:
                    content = candidate.get("content", {})
                    parts = content.get("parts", [])
                    for part in parts:
                        if "inlineData" in part:
                            audio_b64 = part["inlineData"].get("data", "")
                            if audio_b64:
                                audio_bytes = base64.b64decode(audio_b64)
                                # Cache the audio
                                self.audio_cache.put(cache_key, audio_bytes)
                                print(f"✅ Generated and cached audio ({len(audio_bytes)} bytes)")
                                return audio_bytes

                return None

            except requests.exceptions.Timeout:
                print(f"⏱️ Timeout on attempt {attempt + 1}/{max_retries + 1}")
                if attempt < max_retries:
                    print(f"   Retrying in {retry_delay}s...")
                    time.sleep(retry_delay)
                    retry_delay *= 2  # Exponential backoff
                else:
                    print(f"❌ All retries exhausted")
                    return None
            except Exception as e:
                print(f"❌ Generation error: {e}")
                return None

    def _play_audio_direct(self, audio_bytes: bytes) -> bool:
        """
        Play audio directly from memory without temp files.
        Uses in-memory WAV for proper format handling.
        """
        if not audio_bytes:
            return False

        audio = None
        stream = None

        try:
            # Clear stop event
            self.stop_playback_event.clear()

            # Create in-memory WAV file
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, 'wb') as wf:
                wf.setnchannels(self.channels)
                wf.setsampwidth(self.sample_width)
                wf.setframerate(self.sample_rate)
                wf.writeframes(audio_bytes)

            # Rewind buffer
            wav_buffer.seek(0)

            # Create PyAudio instance
            audio = pyaudio.PyAudio()

            # Open WAV from memory
            with wave.open(wav_buffer, 'rb') as wf:
                stream = audio.open(
                    format=audio.get_format_from_width(wf.getsampwidth()),
                    channels=wf.getnchannels(),
                    rate=wf.getframerate(),
                    output=True
                )

                print("▶️ Playing audio (direct from RAM)...")

                # Stream audio with interrupt checking
                chunk_size = 1024
                data = wf.readframes(chunk_size)
                while data and not self.stop_playback_event.is_set():
                    stream.write(data)
                    data = wf.readframes(chunk_size)

                if self.stop_playback_event.is_set():
                    print("⏹️ Playback interrupted")
                    return False
                else:
                    print("✅ Playback complete")
                    return True

        except Exception as e:
            print(f"❌ Playback error: {e}")
            return False

        finally:
            # Cleanup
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

    def speak(self, text: str) -> bool:
        """
        Speak text (blocking mode - waits for playback to complete)

        Args:
            text: Text to speak

        Returns:
            True if successful
        """
        if not text or not text.strip():
            return False

        try:
            # Stop any current playback
            self.interrupt_speech()

            # Generate/retrieve audio (with caching)
            audio_bytes = self._generate_and_cache(text)
            if not audio_bytes:
                return False

            # Play audio in separate thread
            with self.playback_lock:
                self.current_playback_thread = threading.Thread(
                    target=self._play_audio_direct,
                    args=(audio_bytes,),
                    daemon=True
                )
                self.current_playback_thread.start()

            # Wait for completion
            self.current_playback_thread.join(timeout=30)

            return True

        except Exception as e:
            print(f"❌ Speak error: {e}")
            return False

    def speak_ultra_fast(self, text: str, wait_for_playback: bool = False) -> bool:
        """
        Ultra-fast non-blocking speech.
        Returns immediately after starting playback (unless wait_for_playback=True).

        Args:
            text: Text to speak
            wait_for_playback: If True, wait for playback to complete

        Returns:
            True if started successfully
        """
        if not text or not text.strip():
            return False

        try:
            # Stop any current playback
            self.interrupt_speech()

            # Check cache first for instant playback
            cache_key = self._get_cache_key(text)
            cached_audio = self.audio_cache.get(cache_key)

            if cached_audio:
                # Instant playback from cache
                print(f"⚡ INSTANT playback from cache")
                with self.playback_lock:
                    self.current_playback_thread = threading.Thread(
                        target=self._play_audio_direct,
                        args=(cached_audio,),
                        daemon=True
                    )
                    self.current_playback_thread.start()
                
                # Wait if requested
                if wait_for_playback and self.current_playback_thread:
                    self.current_playback_thread.join(timeout=30)
                
                return True

            # Not in cache - generate async and play when ready
            print(f"⏳ Generating audio async...")

            def generate_and_play():
                audio_bytes = self._generate_and_cache(text)
                if audio_bytes:
                    self._play_audio_direct(audio_bytes)
                else:
                    print("❌ Failed to generate audio")

            with self.playback_lock:
                self.current_playback_thread = threading.Thread(
                    target=generate_and_play,
                    daemon=True
                )
                self.current_playback_thread.start()

            # Wait if requested
            if wait_for_playback and self.current_playback_thread:
                self.current_playback_thread.join(timeout=30)

            return True

        except Exception as e:
            print(f"❌ Ultra-fast speak error: {e}")
            return False

    def interrupt_speech(self):
        """Interrupt any current speech playback immediately"""
        self.stop_playback_event.set()

        # Wait for current thread to stop (with short timeout)
        with self.playback_lock:
            if self.current_playback_thread and self.current_playback_thread.is_alive():
                self.current_playback_thread.join(timeout=0.2)

    def get_engine_info(self) -> Dict[str, Any]:
        """Get TTS engine information"""
        cache_stats = self.audio_cache.get_stats()
        return {
            "engine": "gemini-optimized",
            "model": self.model_name,
            "voice": self.voice_name,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "cache": cache_stats
        }

    def cleanup(self):
        """Clean up resources"""
        try:
            self.interrupt_speech()
            self.executor.shutdown(wait=False)
        except Exception as e:
            print(f"⚠️ Cleanup error: {e}")


# Test function
def test_optimized_tts():
    """Test the optimized TTS handler"""
    print("🧪 Testing Optimized Gemini TTS Handler")
    print("=" * 60)

    try:
        handler = OptimizedGeminiTTSHandler()

        # Wait for pre-warming
        print("\n⏳ Waiting 3 seconds for cache pre-warming...")
        time.sleep(3)

        # Get engine info
        info = handler.get_engine_info()
        print(f"\n📊 Engine Info:")
        print(f"  Model: {info['model']}")
        print(f"  Voice: {info['voice']}")
        print(f"  Cache: {info['cache']}")
        print()

        # Test 1: First call (should be cached from pre-warm)
        test_text = "ආයුබෝවන්, සම්පත් බැංකුවට ඔබව සාදරයෙන් පිළිගන්නෙමු."
        print(f"🔥 Test 1: Pre-warmed phrase")
        print(f"   Text: {test_text}")
        start = time.time()
        success = handler.speak_ultra_fast(test_text)
        elapsed = time.time() - start
        print(f"   Result: {'✅' if success else '❌'} ({elapsed*1000:.0f}ms)")
        time.sleep(3)  # Wait for playback

        # Test 2: New phrase (will generate)
        new_text = "ඔබේ ගිණුම සාර්ථකව යාවත්කාලීන කරන ලදී."
        print(f"\n🔥 Test 2: New phrase (first time)")
        print(f"   Text: {new_text}")
        start = time.time()
        success = handler.speak_ultra_fast(new_text)
        elapsed = time.time() - start
        print(f"   Result: {'✅' if success else '❌'} ({elapsed*1000:.0f}ms to start)")
        time.sleep(5)  # Wait for generation + playback

        # Test 3: Repeat (should be instant from cache)
        print(f"\n🔥 Test 3: Repeated phrase (should be instant)")
        print(f"   Text: {new_text}")
        start = time.time()
        success = handler.speak_ultra_fast(new_text)
        elapsed = time.time() - start
        print(f"   Result: {'✅' if success else '❌'} ({elapsed*1000:.0f}ms)")
        time.sleep(3)  # Wait for playback

        # Final stats
        final_info = handler.get_engine_info()
        print(f"\n📊 Final Cache Stats:")
        print(f"   Size: {final_info['cache']['size']} entries")
        print(f"   Hits: {final_info['cache']['hits']}")
        print(f"   Misses: {final_info['cache']['misses']}")
        print(f"   Hit Rate: {final_info['cache']['hit_rate']}")

        handler.cleanup()
        print("\n✅ All tests complete!")

    except Exception as e:
        print(f"❌ Test error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    # Load environment variables
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).parent.parent / '.env')

    test_optimized_tts()
