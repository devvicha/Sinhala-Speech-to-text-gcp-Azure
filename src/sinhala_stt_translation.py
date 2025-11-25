import os
import threading
import time
from pathlib import Path

import azure.cognitiveservices.speech as speechsdk
import pyaudio
from deep_translator import GoogleTranslator
from dotenv import load_dotenv

# Load environment variables from project .env
load_dotenv(dotenv_path=Path(__file__).parent.parent / '.env')

# Initialize the translator
translator = GoogleTranslator(source='si', target='en')

def translate_to_english(text: str) -> str:
    """Translate Sinhala text to English."""
    try:
        translated = translator.translate(text)
        return translated
    except Exception as e:
        print(f"Translation error: {e}")
        return text

def _find_iphone_microphone():
    """Return (device_index, name) for an iPhone mic if present."""
    pa = pyaudio.PyAudio()
    try:
        for idx in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(idx)
            name = info.get("name", "")
            if "iphone" in name.lower() and int(info.get("maxInputChannels", 0)) > 0:
                return idx, name
    finally:
        pa.terminate()
    return None, None


def _create_audio_config_for_device(device_index, rate, channels=1):
    """Create an AudioConfig that streams audio from the selected device."""
    pa = pyaudio.PyAudio()
    chunk = max(320, int(rate / 10))
    stream = pa.open(
        format=pyaudio.paInt16,
        channels=channels,
        rate=rate,
        input=True,
        frames_per_buffer=chunk,
        input_device_index=device_index,
    )

    audio_format = speechsdk.audio.AudioStreamFormat(
        samples_per_second=rate,
        bits_per_sample=16,
        channels=channels,
    )
    push_stream = speechsdk.audio.PushAudioInputStream(stream_format=audio_format)
    audio_config = speechsdk.audio.AudioConfig(stream=push_stream)
    stop_event = threading.Event()

    def _pump_audio():
        first_chunk_logged = False
        while not stop_event.is_set():
            try:
                data = stream.read(chunk, exception_on_overflow=False)
                if data:
                    push_stream.write(data)
                    if not first_chunk_logged:
                        print(f"🎧 Streaming audio from device #{device_index} at {rate} Hz")
                        first_chunk_logged = True
            except Exception as audio_err:
                print(f"❌ Audio stream error: {audio_err}")
                break

        stop_event.set()
        try:
            push_stream.close()
        except Exception:
            pass
        try:
            stream.stop_stream()
            stream.close()
        except Exception:
            pass
        try:
            pa.terminate()
        except Exception:
            pass

    threading.Thread(target=_pump_audio, daemon=True).start()
    return audio_config, stop_event


def recognize_sinhala_speech():
    """Recognize Sinhala speech and translate to English."""
    speech_key = os.getenv('AZURE_SPEECH_KEY')
    service_region = os.getenv('AZURE_SPEECH_REGION')

    if not speech_key or not service_region:
        print("❌ Azure Speech key and region are required!")
        return

    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=service_region)
    speech_config.speech_recognition_language = 'si-LK'

    iphone_index, iphone_name = _find_iphone_microphone()
    audio_stop_event = None
    target_rate = int(os.getenv('AZURE_INPUT_RATE', '16000'))
    target_channels = int(os.getenv('AZURE_INPUT_CHANNELS', '1'))

    if iphone_index is not None:
        print(f"📱 iPhone microphone detected: {iphone_name} (#{iphone_index})")
        audio_config, audio_stop_event = _create_audio_config_for_device(
            iphone_index,
            rate=target_rate,
            channels=target_channels,
        )
    else:
        print("🎤 Using default system microphone")
        audio_config = speechsdk.audio.AudioConfig(use_default_microphone=True)
    speech_recognizer = speechsdk.SpeechRecognizer(speech_config=speech_config, audio_config=audio_config)

    print("🎤 Speak something in Sinhala...")

    def recognized_callback(evt):
        if evt.result.reason == speechsdk.ResultReason.RecognizedSpeech:
            sinhala_text = evt.result.text
            print(f"✅ Recognized (Sinhala): {sinhala_text}")
            english_translation = translate_to_english(sinhala_text)
            print(f"🌐 Translated (English): {english_translation}")
        elif evt.result.reason == speechsdk.ResultReason.NoMatch:
            print("🤷‍♀️ No speech could be recognized.")

    speech_recognizer.recognized.connect(recognized_callback)

    def canceled_callback(evt):
        print(f"❌ Recognition canceled: {evt.reason}")
        if getattr(evt, "error_details", None):
            print(f"   ↳ Details: {evt.error_details}")

    speech_recognizer.canceled.connect(canceled_callback)
    speech_recognizer.session_started.connect(lambda evt: print("🟢 Recognition session started."))
    speech_recognizer.session_stopped.connect(lambda evt: print("🔴 Recognition session ended."))

    def recognizing_callback(evt):
        text = evt.result.text
        if text:
            print(f"⌛ Interim: {text}")

    speech_recognizer.recognizing.connect(recognizing_callback)

    speech_recognizer.start_continuous_recognition()

    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("🛑 Recognition stopped.")
    finally:
        speech_recognizer.stop_continuous_recognition()
        if audio_stop_event:
            audio_stop_event.set()

if __name__ == "__main__":
    recognize_sinhala_speech()
