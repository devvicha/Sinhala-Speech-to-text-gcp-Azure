import os
from pathlib import Path
import azure.cognitiveservices.speech as speechsdk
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

def recognize_sinhala_speech():
    """Recognize Sinhala speech and translate to English."""
    speech_key = os.getenv('AZURE_SPEECH_KEY')
    service_region = os.getenv('AZURE_SPEECH_REGION')

    if not speech_key or not service_region:
        print("❌ Azure Speech key and region are required!")
        return

    # Configure speech recognition
    speech_config = speechsdk.SpeechConfig(subscription=speech_key, region=service_region)
    speech_config.speech_recognition_language = 'si-LK'
    
    # Use default microphone
    audio_config = speechsdk.audio.AudioConfig(use_default_microphone=True)
    speech_recognizer = speechsdk.SpeechRecognizer(speech_config=speech_config, audio_config=audio_config)

    print("🎤 Speak something in Sinhala... (Press Ctrl+C to stop)")

    def recognized_callback(evt):
        if evt.result.reason == speechsdk.ResultReason.RecognizedSpeech:
            sinhala_text = evt.result.text
            print(f"✅ Recognized (Sinhala): {sinhala_text}")
            
            if sinhala_text.strip():
                english_translation = translate_to_english(sinhala_text)
                print(f"🌐 Translated (English): {english_translation}")
        elif evt.result.reason == speechsdk.ResultReason.NoMatch:
            print("🤷‍♀️ No speech could be recognized.")

    speech_recognizer.recognized.connect(recognized_callback)
    speech_recognizer.start_continuous_recognition()

    try:
        while True:
            pass
    except KeyboardInterrupt:
        speech_recognizer.stop_continuous_recognition()
        print("🛑 Recognition stopped.")

if __name__ == "__main__":
    recognize_sinhala_speech()
